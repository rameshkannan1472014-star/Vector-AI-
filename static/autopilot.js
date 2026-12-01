/* Vector Autopilot — Stage 1 preview reconnaissance UI */
(function(){
  const $ = id => document.getElementById(id);
  const events = [
    ["launch","🛰️","Establishing preview connection"],
    ["map","🧭","Mapping page structure"],
    ["links","🔗","Tracing internal navigation"],
    ["limits","🧪","Checking available test coverage"]
  ];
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
  window.vectorAutopilotOpen=function(){
    $("autopilotOverlay").classList.add("open"); $("autopilotOverlay").setAttribute("aria-hidden","false");
  };
  window.vectorAutopilotClose=function(){
    $("autopilotOverlay").classList.remove("open"); $("autopilotOverlay").setAttribute("aria-hidden","true");
  };
  $("autopilotForm").addEventListener("submit", async function(event){
    event.preventDefault();
    const url=$("autopilotUrl").value.trim(), button=$("autopilotRun");
    if(!url) return;
    button.disabled=true; button.textContent="Inspecting…";
    $("autopilotFeed").innerHTML=""; $("autopilotReport").hidden=true;
    $("autopilotState").textContent="RUNNING";
    addEvent("Mission accepted","Validating the preview address before connecting.","working","◎");
    addEvent("🛰️ Establishing preview connection","Requesting the public page safely.","working","🛰️");
    try{
      const response=await fetch("/api/autopilot/inspect",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
      let data={}; try{data=await response.json();}catch(_){}
      if(!response.ok) throw new Error(data.detail||("Inspection returned HTTP "+response.status));
      $("autopilotFeed").innerHTML="";
      (data.events||[]).forEach(item=>{
        const icon=item.phase==="launch"?"🛰️":item.phase==="map"?"🧭":item.phase==="links"?"🔗":"🧪";
        addEvent(item.label,item.detail,item.status,icon);
      });
      $("autopilotState").textContent="REPORT READY";
      const broken=(data.checked_links||[]).filter(x=>!x.ok);
      $("autopilotReport").hidden=false;
      $("autopilotReport").innerHTML="<h3>Preview reconnaissance</h3><p><b>"+escapeText(data.title||"Untitled page")+"</b> · HTTP "+escapeText(data.http_status)+"</p><div class='autopilot-stats'><span><b>"+escapeText(data.inventory.links)+"</b> links</span><span><b>"+escapeText(data.inventory.buttons.length)+"</b> buttons</span><span><b>"+escapeText(data.inventory.forms)+"</b> forms</span><span><b>"+escapeText(data.inventory.input_controls)+"</b> inputs</span></div><p>"+(broken.length?escapeText(broken.length)+" internal link(s) need attention.":"No failed internal links found in the checked sample.")+"</p><p class='autopilot-caution'>Browser clicking, screenshots, console/network inspection, deployment and code repair are not enabled in this stage.</p>";
      if(broken.length) broken.forEach(x=>addEvent("Navigation needs attention",x.url+" · "+(x.status_code||x.error||"unavailable"),"warning","⚠️"));
    }catch(error){
      $("autopilotState").textContent="MISSION FAILED";
      addEvent("Preview inspection failed",error.message||"Unknown error","failed","⚠️");
    }finally{button.disabled=false;button.textContent="Inspect preview";}
  });
})();
