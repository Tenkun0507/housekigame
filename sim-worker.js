let pyodide;

async function initialize() {
  importScripts("https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js");
  pyodide = await loadPyodide({indexURL:"https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"});
  await pyodide.loadPackage("numpy");
  for (const file of ["market.py","simulate.py","analyze.py","browser_runner.py"]) {
    const response = await fetch(file);
    if (!response.ok) throw new Error(`${file} を読み込めませんでした`);
    pyodide.FS.writeFile(file, await response.text());
  }
  await pyodide.runPythonAsync("import browser_runner");
  postMessage({type:"ready"});
}

const initialized = initialize().catch(error => postMessage({type:"error", message:error.message}));

onmessage = async event => {
  if (event.data.type !== "run") return;
  try {
    await initialized;
    const config = event.data.config;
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
    postMessage({type:"result", report, rows});
  } catch (error) {
    postMessage({type:"error", message:error.message || String(error)});
  }
};
