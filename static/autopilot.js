/* Vector Autopilot — preview reconnaissance + optional remote Chromium smoke tests */
(function(){
  const $ = id => document.getElementById(id);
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
  function setBusy(busy, label){
    $("autopilotRun").disabled=busy;
    $("autopilotBrowserRun").disabled=busy;
    $("autopilotRun").textContent=busy?"Working…":"Inspect preview";
    $("autopilotBrowserRun").textContent=busy?"Working…":(label||"Run browser checks");
  }
  function beginMission(){
    $("autopilotFeed").innerHTML="";
    $("autopilotReport").hidden=true;
    $("autopilotState").textContent="RUNNING";
    addEvent("Mission accepted","Checking the preview before interacting with it.","working","◎");
  }
  function renderEvents(items){
    (items||[]).forEach(item=>{
      const icon=item.phase==="launch"?"🛰️":item.phase==="map"?"🧭":item.phase==="links"?"🔗":item.phase==="browser"?"🧪":item.phase==="navigate"?"🌐":item.phase==="controls"?"🎛️":item.phase==="interaction"?"🖱️":"🔬";
      addEvent(item.label,item.detail,item.status,icon);
    });
  }
  window.vectorAutopilotOpen=function(){
    const overlay=$("autopilotOverlay");
    if(!overlay) return;
    overlay.classList.add("open");
    overlay.setAttribute("aria-hidden","false");
    document.body.classList.add("autopilot-open");
    const url=$("autopilotUrl");
    if(url) window.setTimeout(()=>url.focus({preventScroll:true}),80);
  };
  window.vectorAutopilotClose=function(){
    const overlay=$("autopilotOverlay");
    if(!overlay) return;
    overlay.classList.remove("open");
    overlay.setAttribute("aria-hidden","true");
    document.body.classList.remove("autopilot-open");
  };
  document.addEventListener("keydown",event=>{
    if(event.key==="Escape" && $("autopilotOverlay")?.classList.contains("open")) window.vectorAutopilotClose();
  });
  $("autopilotOverlay").addEventListener("click",event=>{
    if(event.target===$("autopilotOverlay")) window.vectorAutopilotClose();
  });
  const browserButton=document.createElement("button");
  browserButton.id="autopilotBrowserRun"; browserButton.type="button"; browserButton.textContent="Run browser checks";
  browserButton.className="autopilot-browser-button";
  $("autopilotRun").insertAdjacentElement("afterend",browserButton);

  $("autopilotForm").addEventListener("submit", async function(event){
    event.preventDefault();
    const url=$("autopilotUrl").value.trim();
    if(!url) return;
    beginMission(); setBusy(true);
    addEvent("🛰️ Establishing preview connection","Requesting the public page safely.","working","🛰️");
    try{
      const response=await fetch("/api/autopilot/inspect",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
      let data={}; try{data=await response.json();}catch(_){}
      if(!response.ok) throw new Error(data.detail||("Inspection returned HTTP "+response.status));
      renderEvents(data.events);
      $("autopilotState").textContent="REPORT READY";
      const broken=(data.checked_links||[]).filter(x=>!x.ok);
      $("autopilotReport").hidden=false;
      $("autopilotReport").innerHTML="<h3>Preview reconnaissance</h3><p><b>"+escapeText(data.title||"Untitled page")+"</b> · HTTP "+escapeText(data.http_status)+"</p><div class='autopilot-stats'><span><b>"+escapeText(data.inventory.links)+"</b> links</span><span><b>"+escapeText(data.inventory.buttons.length)+"</b> buttons</span><span><b>"+escapeText(data.inventory.forms)+"</b> forms</span><span><b>"+escapeText(data.inventory.input_controls)+"</b> inputs</span></div><p>"+(broken.length?escapeText(broken.length)+" internal link(s) need attention.":"No failed internal links found in the checked sample.")+"</p><p class='autopilot-caution'>This is a static inspection. Use Run browser checks for real Chromium interaction when the remote runner is configured.</p>";
      if(broken.length) broken.forEach(x=>addEvent("Navigation needs attention",x.url+" · "+(x.status_code||x.error||"unavailable"),"warning","⚠️"));
    }catch(error){
      $("autopilotState").textContent="MISSION FAILED";
      addEvent("Preview inspection failed",error.message||"Unknown error","failed","⚠️");
    }finally{setBusy(false);}
  });

  browserButton.addEventListener("click",async function(){
    const url=$("autopilotUrl").value.trim();
    if(!url){$("autopilotUrl").focus();return;}
    beginMission(); setBusy(true);
    addEvent("🧭 Preparing browser session","Opening an isolated remote Chromium session.","working","🧭");
    try{
      const response=await fetch("/api/autopilot/browser-check",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
      let data={}; try{data=await response.json();}catch(_){}
      if(!response.ok) throw new Error(data.detail||("Browser check returned HTTP "+response.status));
      renderEvents(data.events);
      $("autopilotState").textContent="BROWSER REPORT READY";
      const clicked=(data.click_results||[]).filter(x=>x.result==="clicked").length;
      const failed=(data.javascript_errors||[]);
      let html="<h3>Browser test report</h3><p><b>"+escapeText(data.title||"Untitled page")+"</b></p><div class='autopilot-stats'><span><b>"+clicked+"</b> controls clicked</span><span><b>"+failed.length+"</b> JS errors</span><span><b>"+(data.click_results||[]).length+"</b> controls tested</span><span><b>1</b> screenshot</span></div>";
      if(data.click_results&&data.click_results.length) html+="<h4>Control results</h4><ul>"+data.click_results.map(x=>"<li>"+escapeText(x.label)+" — "+escapeText(x.result)+(x.detail?" · "+escapeText(x.detail):"")+"</li>").join("")+"</ul>";
      if(failed.length) html+="<h4>JavaScript / console errors</h4><ul>"+failed.map(x=>"<li>"+escapeText(x)+"</li>").join("")+"</ul>";
      if(data.screenshot_jpeg_base64) html+="<h4>Latest browser screenshot</h4><img class='autopilot-screenshot' alt='Browser test screenshot' src='data:image/jpeg;base64,"+data.screenshot_jpeg_base64+"'>";
      html+="<p class='autopilot-caution'>This test skips forms and consequential actions. It diagnoses issues but does not edit code or deploy fixes.</p>";
      $("autopilotReport").innerHTML=html; $("autopilotReport").hidden=false;
    }catch(error){
      $("autopilotState").textContent="BROWSER CHECK UNAVAILABLE";
      addEvent("Browser check could not start",error.message||"Unknown error","warning","⚠️");
    }finally{setBusy(false);}
  });
})();
