const $ = id => document.getElementById(id);
const BUILD_VERSION = "20261213-1";
const colors = {red:"#dc554e",blue:"#3974c5",green:"#1f9d73",yellow:"#d7a80d",black:"#343a40",white:"#aab4b0"};
const labels = {red:"赤",blue:"青",green:"緑",yellow:"黄",black:"黒",white:"白"};
const colorOrder = ["red","blue","green","yellow","black","white"];
let defaultConfig, worker, latest, seedRunning=false, packRunning=false;

async function loadConfig() {
  defaultConfig = await fetch(`configs/condition_e.json?v=${BUILD_VERSION}`, {cache:"no-store"}).then(r => r.json());
  setConfig(structuredClone(defaultConfig));
}

function setConfig(config) {
  $("configEditor").value = JSON.stringify(config,null,2);
  $("games").value = config.games_per_player_count;
  document.querySelectorAll('input[name="players"]').forEach(input => input.checked=config.players.includes(Number(input.value)));
  $("maxColors").value=config.market_operation.max_colors_per_action;
  $("sameSpaces").value=config.market_operation.same_color_spaces;
  $("differentSpaces").value=config.market_operation.different_color_spaces;
  $("purpleSpaces").value=config.purple.move_spaces;
  $("purpleInitial").value=config.purple.initial;
  $("purplePoints").value=config.purple.points_each;
  $("cardsPerPlayer").value=config.ending.cards_per_player;
  $("emptyColors").value=config.ending.empty_market_colors;
  $("basePoints").value=config.base_points??0;
  $("whiteSetSize").value=config.bonuses.white_set.size;
  $("whiteSetPoints").value=config.bonuses.white_set.points;
  $("rainbowPoints").value=config.bonuses.rainbow_set.points;
  renderTracks(config.tracks);
}

function renderTracks(tracks) {
  const positions=tracks.red.map((_,i)=>i-8);
  $("tracksEditor").innerHTML=`<thead><tr><th>色＼位置</th>${positions.map(p=>`<th class="position">${p>0?'+':''}${p}</th>`).join('')}</tr></thead><tbody>`+
    colorOrder.map(color=>`<tr><th style="color:${colors[color]}">${labels[color]}</th>${tracks[color].map((value,i)=>`<td><input class="track-value" data-color="${color}" data-index="${i}" type="number" value="${value}" aria-label="${labels[color]} ${positions[i]}マス"></td>`).join('')}</tr>`).join('')+`</tbody>`;
}

function tracksFromTable() {
  const tracks=Object.fromEntries(colorOrder.map(color=>[color,[]]));
  document.querySelectorAll('.track-value').forEach(input=>tracks[input.dataset.color][Number(input.dataset.index)]=Number(input.value));
  return tracks;
}

function syncTracksToJson() {
  try { const config=JSON.parse($("configEditor").value); config.tracks=tracksFromTable(); $("configEditor").value=JSON.stringify(config,null,2); } catch (_) {}
}

function currentConfig() {
  const config=JSON.parse($("configEditor").value);
  config.games_per_player_count=Number($("games").value);
  config.players=[...document.querySelectorAll('input[name="players"]:checked')].map(input=>Number(input.value));
  config.tracks=tracksFromTable();
  config.base_points=Number($("basePoints").value);
  config.market_operation.max_colors_per_action=Number($("maxColors").value);
  config.market_operation.same_color_spaces=Number($("sameSpaces").value);
  config.market_operation.different_color_spaces=Number($("differentSpaces").value);
  config.purple.move_spaces=Number($("purpleSpaces").value);
  config.purple.initial=Number($("purpleInitial").value);
  config.purple.points_each=Number($("purplePoints").value);
  config.ending.cards_per_player=Number($("cardsPerPlayer").value);
  config.ending.empty_market_colors=Number($("emptyColors").value);
  config.bonuses.white_set.size=Number($("whiteSetSize").value);
  config.bonuses.white_set.points=Number($("whiteSetPoints").value);
  config.bonuses.rainbow_set.points=Number($("rainbowPoints").value);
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
    } else if(data.type==="seedResult") {
      seedRunning=false; $("seedButton").disabled=false; $("seedStatus").textContent="再現完了"; renderSeedDetail(data.game);
    } else if(data.type==="packProgress") {
      $("packStatus").textContent=`AI解析パック作成中：名勝負 ${data.completed} / ${data.total}`;
    } else if(data.type==="packResult") {
      packRunning=false; $("downloadPack").disabled=false; $("packStatus").textContent="AI解析パックをダウンロードしました。このJSONをChatGPTへ送ってね。";
      download("gem-market-ai-pack.json",JSON.stringify(data.pack,null,2));
    } else if(data.type==="error") {
      if (packRunning) { packRunning=false; $("downloadPack").disabled=false; $("packStatus").textContent=`パック作成エラー：${data.message}`; return; }
      if (seedRunning) { seedRunning=false; $("seedButton").disabled=false; $("seedStatus").textContent=`再現エラー：${data.message}`; return; }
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
  $("summaryCards").innerHTML=metric(report.games.toLocaleString(),"総試合数")+metric(s.mean_turns.toFixed(1),"平均手番数")+metric(`${s.purple_spent_pct.toFixed(1)}%`,"紫消費率")+metric(`${s.unique_win_pct.toFixed(1)}%`,"単独勝者で決着")+metric(`${s.last_turn_leader_change_pct.toFixed(1)}%`,"最終手番で首位交代");
  renderBars("decisiveChart",s.color_decisive_pct,"%",Math.max(100,...Object.values(s.color_decisive_pct)));
  renderBars("targetChart",s.operation_targets,"",Math.max(1,...Object.values(s.operation_targets)));
  const g=report.highlights.closest_finish;
  const margin=[...g.scores].sort((a,b)=>b-a); const gap=margin[0]-margin[1];
  $("highlightGame").innerHTML=`<p>最僅差ゲーム（seed: ${g.seed}）</p><div class="game-grid"><div><span>人数</span><b>${g.players}人</b></div><div><span>手番数</span><b>${g.turns}</b></div><div><span>得点</span><b>${g.scores.join(" / ")}</b></div><div><span>1・2位差</span><b>${gap.toFixed(1)}点</b></div></div>`;
  $("notableGames").innerHTML=report.notable_games.map(game=>`<button class="seed-chip" data-seed="${game.seed}" data-players="${game.players}">${game.reason}<small>${game.players}人・${game.turns}手番</small><small>${game.seed}</small></button>`).join('');
  document.querySelectorAll('.seed-chip').forEach(button=>button.onclick=()=>{$("seedInput").value=button.dataset.seed;$("seedPlayers").value=button.dataset.players;$("seedInput").scrollIntoView({behavior:'smooth',block:'center'});});
  $("results").hidden=false; $("results").scrollIntoView({behavior:"smooth",block:"start"});
}

function runSeed() {
  try {
    const seed=Number($("seedInput").value), players=Number($("seedPlayers").value);
    if (!Number.isInteger(seed)) throw new Error('シード値を入力してね');
    seedRunning=true; $("seedButton").disabled=true; $("seedStatus").textContent="1試合を再現中…"; $("seedDetail").innerHTML="";
    worker.postMessage({type:'runSeed',config:latest?.config || currentConfig(),seed,players});
  } catch(error) { $("seedStatus").textContent=error.message; }
}

function renderSeedDetail(game) {
  const actionText=turn=>turn.operation?.length ? turn.operation.map(([target,payment,delta])=>`${labels[colorOrder[target]]}を${delta>0?'+':''}${delta}（${payment===6?'紫':labels[colorOrder[payment]]}払い）`).join('、') : turn.card ? `カード${turn.card[1]+1}を獲得` : 'パス';
  const rows=game.history.map(turn=>`<tr><td>${turn.turn}</td><td>P${turn.player+1}</td><td>${actionText(turn)}</td><td>${turn.prices.join(' / ')}</td><td>${turn.scores.join(' / ')}</td><td>${turn.stock.join(' / ')}</td></tr>`).join('');
  $("seedDetail").innerHTML=`<div class="game-grid"><div><span>勝者</span><b>${game.winners.map(i=>`P${i+1}`).join('・')}</b></div><div><span>最終得点</span><b>${game.scores.join(' / ')}</b></div><div><span>最終相場</span><b>${game.prices.join(' / ')}</b></div><div><span>終了理由</span><b>${game.trigger}</b></div></div><p>表内の色順：赤 / 青 / 緑 / 黄 / 黒 / 白</p><div class="turn-scroll"><table class="turn-table"><thead><tr><th>手番</th><th>人</th><th>行動</th><th>相場</th><th>暫定得点</th><th>市場在庫</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function buildAnalysisPack() {
  if (!latest) return;
  packRunning=true; $("downloadPack").disabled=true; $("packStatus").textContent="名勝負5件を詳しく再現しています…";
  worker.postMessage({type:'buildPack',config:latest.config,report:latest.report,notable:latest.report.notable_games});
}

function renderBars(id,data,suffix,max) {
  $(id).innerHTML=Object.entries(data).map(([key,value])=>`<div class="bar-row"><b>${labels[key]}</b><div class="bar-track"><div class="bar" style="width:${100*value/max}%;background:${colors[key]}"></div></div><span class="bar-value">${Number(value).toFixed(suffix?1:0)}${suffix}</span></div>`).join("");
}

function download(name,text,type="application/json") {const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([text],{type}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}

$("runButton").onclick=startRun; $("cancelButton").onclick=cancelRun;
$("resetButton").onclick=()=>setConfig(structuredClone(defaultConfig));
$("applyJsonButton").onclick=()=>{try{setConfig(JSON.parse($("configEditor").value));$("configError").textContent="";}catch(error){$("configError").textContent=`JSONエラー：${error.message}`;}};
$("seedButton").onclick=runSeed;
$("downloadPack").onclick=buildAnalysisPack;
$("downloadAnalysis").onclick=()=>download("gem-market-analysis.json",JSON.stringify(latest.report,null,2));
$("downloadGames").onclick=()=>download("gem-market-games.jsonl",latest.rows.map(r=>JSON.stringify(r)).join("\n")+"\n","application/x-ndjson");
$("configEditor").addEventListener("input",()=>{$("configError").textContent=""});
$("tracksEditor").addEventListener("input",syncTracksToJson);
$("positivePreset").onclick=()=>{const c=currentConfig(); c.base_points=3; for(const k of ["red","blue","black"]) c.tracks[k]=c.tracks[k].map((v,i)=>i<3?Math.min(v,-4):Math.max(v,0)); c.tracks.green=c.tracks.green.map(v=>Math.max(v,0)); setConfig(c);};
loadConfig().catch(e=>$("configError").textContent=e.message); makeWorker();
