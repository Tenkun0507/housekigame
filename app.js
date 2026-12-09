const $ = id => document.getElementById(id);
const BUILD_VERSION = "20261209-2";
const colors = {red:"#dc554e",blue:"#3974c5",green:"#1f9d73",yellow:"#d7a80d",black:"#343a40",white:"#aab4b0"};
const labels = {red:"赤",blue:"青",green:"緑",yellow:"黄",black:"黒",white:"白"};
let defaultConfig, worker, latest;

async function loadConfig() {
  defaultConfig = await fetch("configs/condition_e.json").then(r => r.json());
  setConfig(structuredClone(defaultConfig));
}

function setConfig(config) {
  $("configEditor").value = JSON.stringify(config,null,2);
  $("games").value = config.games_per_player_count;
  [...$("players").options].forEach(o => o.selected=config.players.includes(Number(o.value)));
  $("maxColors").value=config.market_operation.max_colors_per_action;
  $("sameSpaces").value=config.market_operation.same_color_spaces;
  $("differentSpaces").value=config.market_operation.different_color_spaces;
  $("purpleSpaces").value=config.purple.move_spaces;
  $("purpleInitial").value=config.purple.initial;
  $("purplePoints").value=config.purple.points_each;
  $("cardsPerPlayer").value=config.ending.cards_per_player;
  $("emptyColors").value=config.ending.empty_market_colors;
}

function currentConfig() {
  const config=JSON.parse($("configEditor").value);
  config.games_per_player_count=Number($("games").value);
  config.players=[...$("players").selectedOptions].map(o=>Number(o.value));
  config.market_operation.max_colors_per_action=Number($("maxColors").value);
  config.market_operation.same_color_spaces=Number($("sameSpaces").value);
  config.market_operation.different_color_spaces=Number($("differentSpaces").value);
  config.purple.move_spaces=Number($("purpleSpaces").value);
  config.purple.initial=Number($("purpleInitial").value);
  config.purple.points_each=Number($("purplePoints").value);
  config.ending.cards_per_player=Number($("cardsPerPlayer").value);
  config.ending.empty_market_colors=Number($("emptyColors").value);
  if (!config.players.length) throw new Error("参加人数を1つ以上選んでね");
  return config;
}

function makeWorker() {
  worker = new Worker(`sim-worker.js?v=${BUILD_VERSION}`);
  worker.onmessage = ({data}) => {
    if(data.type==="ready") {
      $("engineStatus").classList.add("ready"); $("engineStatus").lastChild.textContent="計算エンジン準備完了";
      $("runButton").disabled=false; $("progressText").textContent="実験条件を設定して開始";
    } else if(data.type==="progress") {
      const pct=100*data.completed/data.total; $("progressBar").style.width=`${pct}%`; $("progressText").textContent=`${data.completed.toLocaleString()} / ${data.total.toLocaleString()}戦`;
    } else if(data.type==="result") {
      latest=data; renderResults(data.report); finishRun("完了！");
    } else if(data.type==="error") {
      $("configError").textContent=data.message || "計算エンジンの読み込みに失敗しました。ページを再読み込みしてね。";
      finishRun("エラーが発生しました");
      if (data.phase === "initialize" || !$("engineStatus").classList.contains("ready")) {
        $("runButton").disabled=true;
        $("engineStatus").lastChild.textContent="計算エンジン読込失敗";
      }
    }
  };
}

function startRun() {
  $("configError").textContent="";
  try {
    const config=currentConfig();
    $("configEditor").value=JSON.stringify(config,null,2);
    $("runButton").disabled=true; $("cancelButton").hidden=false; $("results").hidden=true;
    $("progressBar").style.width="0"; $("progressText").textContent="計算開始…";
    worker.postMessage({type:"run",config});
  } catch(error) { $("configError").textContent=`設定エラー：${error.message}`; }
}

function finishRun(text) { $("runButton").disabled=false; $("cancelButton").hidden=true; $("progressText").textContent=text; }
function cancelRun() { worker.terminate(); makeWorker(); finishRun("中止しました"); $("runButton").disabled=true; $("engineStatus").classList.remove("ready"); $("engineStatus").lastChild.textContent="再準備中"; }

function metric(value,label){return `<div class="metric"><strong>${value}</strong><span>${label}</span></div>`}
function renderResults(report) {
  const s=report.overall;
  $("summaryCards").innerHTML=metric(report.games.toLocaleString(),"総試合数")+metric(s.mean_turns.toFixed(1),"平均手番数")+metric(`${s.purple_spent_pct.toFixed(1)}%`,"紫消費率")+metric(`${s.last_turn_leader_change_pct.toFixed(1)}%`,"最終手番で首位交代");
  renderBars("decisiveChart",s.color_decisive_pct,"%",Math.max(100,...Object.values(s.color_decisive_pct)));
  renderBars("targetChart",s.operation_targets,"",Math.max(1,...Object.values(s.operation_targets)));
  const g=report.highlights.closest_finish;
  const margin=[...g.scores].sort((a,b)=>b-a); const gap=margin[0]-margin[1];
  $("highlightGame").innerHTML=`<p>最僅差ゲーム（seed: ${g.seed}）</p><div class="game-grid"><div><span>人数</span><b>${g.players}人</b></div><div><span>手番数</span><b>${g.turns}</b></div><div><span>得点</span><b>${g.scores.join(" / ")}</b></div><div><span>1・2位差</span><b>${gap.toFixed(1)}点</b></div></div>`;
  $("results").hidden=false; $("results").scrollIntoView({behavior:"smooth",block:"start"});
}

function renderBars(id,data,suffix,max) {
  $(id).innerHTML=Object.entries(data).map(([key,value])=>`<div class="bar-row"><b>${labels[key]}</b><div class="bar-track"><div class="bar" style="width:${100*value/max}%;background:${colors[key]}"></div></div><span class="bar-value">${Number(value).toFixed(suffix?1:0)}${suffix}</span></div>`).join("");
}

function download(name,text,type="application/json") {const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([text],{type}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}

$("runButton").onclick=startRun; $("cancelButton").onclick=cancelRun;
$("resetButton").onclick=()=>setConfig(structuredClone(defaultConfig));
$("downloadAnalysis").onclick=()=>download("gem-market-analysis.json",JSON.stringify(latest.report,null,2));
$("downloadGames").onclick=()=>download("gem-market-games.jsonl",latest.rows.map(r=>JSON.stringify(r)).join("\n")+"\n","application/x-ndjson");
$("configEditor").addEventListener("input",()=>{$("configError").textContent=""});
loadConfig().catch(e=>$("configError").textContent=e.message); makeWorker();
