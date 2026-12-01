/* Vector Autopilot — URL verification followed by user-confirmed browser checks */
(function(){
  const $ = id => document.getElementById(id);
  let verifiedUrl = "";
  function escapeText(value){ return String(value == null ? "" : value).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
  function addEvent(label, detail, status, symbol){
    const row=document.createElement("div"); row.className="autopilot-event "+(status||"");
    const mark=document.createElement("div"); mark.className="autopilot-event-mark"; mark.textContent=symbol||"•";
    const copy=document.createElement("div"); copy.className="autopilot-event-copy";
    const title=document.createElement("strong"); title.textContent=label;
    const desc=document.createElement("span"); desc.textContent=detail||"";
    copy.append(title,desc); const tag=document.createElement("small"); tag.textContent=(status||"working").replace(/_/g," ").toUpperCase();
    row.append(mark,copy,tag); $("autopilotFeed").appendChild(row);
  }
  function setBusy(busy){
    $("autopilotRun").disabled=busy;
    $("autopilotConfirmYes").disabled=busy;
    $("autopilotRun").textContent=busy?"Checking…":"Check URL";
    $("autopilotConfirmYes").textContent=busy?"Testing…":"Confirm URL & test";
  }
  function resetActivity(){
    $("autopilotFeed").innerHTML="";
    $("autopilotReport").hidden=true;
    $("autopilotState").textContent="CHECKING";
  }
  function renderEvents(items){
    (items||[]).forEach(item=>{
      const icon=item.phase==="launch"?"🛰️":item.phase==="map"?"🧭":item.phase==="links"?"🔗":item.phase==="browser"?"🧪":item.phase==="navigate"?"🌐":item.phase==="controls"?"🎛️":item.phase==="interaction"?"🖱️":"🔬";
      addEvent(item.label,item.detail,item.status,icon);
    });
  }
  window.vectorAutopilotOpen=function(){
    const overlay=$("autopilotOverlay"); if(!overlay) return;
    overlay.classList.add("open"); overlay.setAttribute("aria-hidden","false");
    document.body.classList.add("autopilot-open");
    window.setTimeout(()=>$("autopilotUrl").focus({preventScroll:true}),80);
  };
  window.vectorAutopilotClose=function(){
    const overlay=$("autopilotOverlay"); if(!overlay) return;
    overlay.classList.remove("open"); overlay.setAttribute("aria-hidden","true");
    document.body.classList.remove("autopilot-open");
  };
  document.addEventListener("keydown",event=>{if(event.key==="Escape"&&$("autopilotOverlay")?.classList.contains("open"))window.vectorAutopilotClose();});
  $("autopilotOverlay").addEventListener("click",event=>{if(event.target===$("autopilotOverlay"))window.vectorAutopilotClose();});
  $("autopilotConfirmNo").addEventListener("click",()=>{
    verifiedUrl=""; $("autopilotConfirm").hidden=true; $("autopilotUrl").focus();
  });
  $("autopilotForm").addEventListener("submit",async event=>{
    event.preventDefault();
    const url=$("autopilotUrl").value.trim(); if(!url) return;
    verifiedUrl=""; $("autopilotConfirm").hidden=true; resetActivity(); setBusy(true);
    addEvent("Checking website address","Verifying that the public website responds and identifying its page.","working","🔎");
    try{
      const response=await fetch("/api/autopilot/inspect",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
      let data={}; try{data=await response.json();}catch(_){}
      if(!response.ok) throw new Error(data.detail||("URL check returned HTTP "+response.status));
      verifiedUrl=data.url||url;
      $("autopilotConfirmDetails").innerHTML="<b>"+escapeText(data.title||"Untitled page")+"</b><br>"+escapeText(verifiedUrl)+"<br>Website response: HTTP "+escapeText(data.http_status)+"<br>"+escapeText(data.inventory?.links||0)+" links · "+escapeText(data.inventory?.buttons?.length||0)+" buttons found";
      $("autopilotConfirm").hidden=false;
      $("autopilotState").textContent="AWAITING CONFIRMATION";
      renderEvents(data.events);
      addEvent("Please confirm the destination","Autopilot will start browser checks only after you confirm this exact URL.","pending","❔");
    }catch(error){
      $("autopilotState").textContent="URL CHECK FAILED";
      addEvent("Could not verify this URL",error.message||"Unknown error","failed","⚠️");
    }finally{setBusy(false);}
  });
  $("autopilotConfirmYes").addEventListener("click",async()=>{
    if(!verifiedUrl) return;
    resetActivity(); setBusy(true);
    addEvent("URL confirmed","Starting safe browser checks for "+verifiedUrl,"passed","✓");
    try{
      const response=await fetch("/api/autopilot/browser-check",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url:verifiedUrl})});
      let data={}; try{data=await response.json();}catch(_){}
      if(!response.ok) throw new Error(data.detail||("Browser check returned HTTP "+response.status));
      renderEvents(data.events);
      $("autopilotState").textContent="BROWSER REPORT READY";
      const clicked=(data.click_results||[]).filter(x=>x.result==="clicked").length;
      const errors=data.javascript_errors||[];
      let report="<h3>Browser test report</h3><p><b>"+escapeText(data.title||"Untitled page")+"</b><br>"+escapeText(data.url||verifiedUrl)+"</p><div class='autopilot-stats'><span><b>"+clicked+"</b> controls clicked</span><span><b>"+errors.length+"</b> JS errors</span><span><b>"+(data.click_results||[]).length+"</b> controls tested</span><span><b>1</b> screenshot</span></div>";
      if(data.click_results?.length) report+="<h4>Control results</h4><ul>"+data.click_results.map(x=>"<li>"+escapeText(x.label)+" — "+escapeText(x.result)+(x.detail?" · "+escapeText(x.detail):"")+"</li>").join("")+"</ul>";
      if(errors.length) report+="<h4>JavaScript / console errors</h4><ul>"+errors.map(x=>"<li>"+escapeText(x)+"</li>").join("")+"</ul>";
      if(data.screenshot_jpeg_base64) report+="<h4>Browser screenshot</h4><img class='autopilot-screenshot' alt='Browser test screenshot' src='data:image/jpeg;base64,"+data.screenshot_jpeg_base64+"'>";
      report+="<p class='autopilot-caution'>These checks skip forms and consequential actions. They diagnose issues but do not edit source code or deploy fixes.</p>";
      $("autopilotReport").innerHTML=report; $("autopilotReport").hidden=false;
    }catch(error){
      $("autopilotState").textContent="BROWSER CHECK UNAVAILABLE";
      addEvent("Browser check could not finish",error.message||"Unknown error","warning","⚠️");
    }finally{setBusy(false);}
  });
})();