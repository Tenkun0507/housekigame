let pyodide;
let initializationError = null;
const BUILD_VERSION = "20261209-6";

async function initialize() {
  importScripts("https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js");
  pyodide = await loadPyodide({indexURL:"https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"});
  await pyodide.loadPackage("numpy");
  for (const file of ["market.py","simulate.py","analyze.py","browser_runner.py"]) {
    const response = await fetch(`${file}?v=${BUILD_VERSION}`, {cache:"no-store"});
    if (!response.ok) throw new Error(`${file} を読み込めませんでした`);
    pyodide.FS.writeFile(file, await response.text());
  }
  await pyodide.runPythonAsync("import browser_runner");
  postMessage({type:"ready"});
}

const initialized = initialize().then(
  () => true,
  error => {
    initializationError = error;
    postMessage({type:"error", phase:"initialize", message:error.message || String(error)});
    return false;
  }
);

onmessage = async event => {
  if (!['run','runSeed','buildPack'].includes(event.data.type)) return;
  try {
    const ready = await initialized;
    if (!ready) throw initializationError || new Error("計算エンジンを初期化できませんでした");
    const config = event.data.config;
    if (event.data.type === 'buildPack') {
      const games = [];
      for (let i=0; i<event.data.notable.length; i++) {
        const item = event.data.notable[i];
        pyodide.globals.set("config_json", JSON.stringify(config));
        pyodide.globals.set("seed_players", item.players);
        pyodide.globals.set("chosen_seed", item.seed);
        const raw = await pyodide.runPythonAsync("browser_runner.run_seed(config_json, seed_players, chosen_seed)");
        games.push({reason:item.reason, game:JSON.parse(raw)});
        postMessage({type:"packProgress", completed:i+1, total:event.data.notable.length});
      }
      postMessage({type:"packResult", pack:{format:"gem-market-ai-pack-v1", created_at:new Date().toISOString(), config, report:event.data.report, notable_games:games}});
      return;
    }
    if (event.data.type === 'runSeed') {
      pyodide.globals.set("config_json", JSON.stringify(config));
      pyodide.globals.set("seed_players", event.data.players);
      pyodide.globals.set("chosen_seed", event.data.seed);
      const raw = await pyodide.runPythonAsync("browser_runner.run_seed(config_json, seed_players, chosen_seed)");
      postMessage({type:"seedResult", game:JSON.parse(raw)});
      return;
    }
    const rows = [];
    const games = Number(config.games_per_player_count);
    const total = games * config.players.length;
    let completed = 0;
    for (const players of config.players) {
      for (let start=0; start<games; start+=100) {
        const count = Math.min(100, games-start);
        pyodide.globals.set("config_json", JSON.stringify(config));
        pyodide.globals.set("player_count", players);
        pyodide.globals.set("batch_start", start);
        pyodide.globals.set("batch_count", count);
        const raw = await pyodide.runPythonAsync("browser_runner.run_batch(config_json, player_count, batch_start, batch_count)");
        rows.push(...JSON.parse(raw));
        completed += count;
        postMessage({type:"progress", completed, total});
        await new Promise(resolve => setTimeout(resolve, 0));
      }
    }
    pyodide.globals.set("rows_json", JSON.stringify(rows));
    const report = JSON.parse(await pyodide.runPythonAsync("browser_runner.build_report(rows_json)"));
    postMessage({type:"result", report, rows, config});
  } catch (error) {
    postMessage({type:"error", message:error.message || String(error)});
  }
};
