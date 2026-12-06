// Loaded after boxedwine-shell.js and before boxedwine.js.
(() => {
  // Desktop = the page area below the toolbar, so the canvas maps 1:1 and the game's battle
  // window (which fills the desktop) shows as much map as fits. Boxedwine squeezes any
  // resolution larger than the page into the page, so never go above it; 640x480 is the
  // game's minimum. ?resolution=WxH overrides.
  // The loading spinner above is hidden once running, so measure only the toolbar row.
  const top = Math.ceil(document.getElementById("pointerLock").parentElement.getBoundingClientRect().height);
  const fit = (n, min) => Math.max(min, Math.floor(n / 8) * 8);
  const autoRes = `${fit(innerWidth, 640)}x${fit(innerHeight - top, 480)}`;
  const query = new URLSearchParams(location.search);
  const zh = query.get("lang") === "zh"; // ?lang=zh: Traditional Chinese build (work in progress)
  const DEFAULTS = `app=${zh ? "vmv2zh" : "vmv2"}&p=vmv2.exe&resolution=${autoRes}`;

  // URL params override the defaults.
  const merged = new URLSearchParams(DEFAULTS);
  query.forEach((v, k) => merged.set(k, v));
  Config.urlParams = decodeURIComponent(merged.toString());
  document.getElementById("showConsole").checked = merged.has("console"); // ?console shows the log

  // +mci feeds the BGM bridge below; ?winedebug=+foo adds more channels.
  const env = [["WINEDEBUG=+mci", merged.get("winedebug")].filter(Boolean).join(",")];
  if (zh) env.push("LANG=zh_TW.UTF-8", "LC_ALL=zh_TW.UTF-8"); // Wine picks code page 950 (Big5)

  // The shell wraps -env values in literal quotes, which breaks the variable name; pass ours unquoted.
  const origParams = getEmulatorParams;
  window.getEmulatorParams = () => {
    const params = origParams();
    params.splice(params.indexOf("/bin/wine"), 0, ...env.flatMap((e) => ["-env", e]));
    return params;
  };

  // --- Registry and fonts, written before Wine starts ----------------------------
  // Wine's reg.exe/regedit.exe are not in Boxedwine's stripped image, so edit system.reg
  // in the persisted root directly; first run starts from the stock copy (dist/system.reg).
  const WINE = "/root/home/username/.wine";
  const REG_PATH = `${WINE}/system.reg`;
  // Pixel font renamed by scripts/make-font.py: under code page 950 Wine already maps dialogs
  // to PMingLiU and links Tahoma etc. to "MINGLIU.TTC,PMingLiu".
  const ZH_FONT = "MINGLIU.TTC";
  const ZH_FONT_ASSET = "zh-pixel-16-big5.ttf";
  const ZH_FACE = "PMingLiU";

  const regKey = (path) => `[${path.replaceAll("\\", "\\\\")}]`;
  const setRegValue = (reg, path, name, data) => {
    const key = regKey(path);
    const line = `"${name}"=${data}`;
    const start = reg.indexOf(key);
    if (start < 0) return `${reg.trimEnd()}\n\n${key} 0\n${line}\n`;
    const end = reg.indexOf("\n\n", start);
    const section = reg.slice(start, end < 0 ? undefined : end);
    const re = new RegExp(`^"${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}"=.*$`, "m");
    const patched = re.test(section) ? section.replace(re, () => line) : `${section}\n${line}`;
    return reg.replace(section, () => patched);
  };

  const regEdits = () => {
    // The game defaults to CD audio, which the browser lacks; 1 = MIDI, which the BGM bridge plays.
    // The game itself only saves this on a clean exit.
    const edits = [["Software\\FALCOM\\VMV2_WIN", "BGM Device", "hex:01,00,00,00"]];
    if (zh) {
      // Game text: CreateFontA("Arial", DEFAULT_CHARSET); Wine has no Arial with CJK glyphs.
      edits.push(["Software\\Microsoft\\Windows NT\\CurrentVersion\\FontSubstitutes", "Arial", `"${ZH_FACE}"`]);
    }
    return edits;
  };

  const fetchOk = async (url) => {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return r;
  };

  const prepareWine = async () => {
    const existing = FS.analyzePath(REG_PATH).exists;
    const reg = existing ? FS.readFile(REG_PATH, { encoding: "utf8" }) : await (await fetchOk("system.reg")).text();
    if (!existing) FS.mkdirTree(WINE);
    FS.writeFile(REG_PATH, regEdits().reduce((r, [path, name, data]) => setRegValue(r, path, name, data), reg));

    const fontPath = `${WINE}/drive_c/windows/Fonts/${ZH_FONT}`;
    const fontVersion = `${WINE}/vm-font-version`;
    if (zh && (!FS.analyzePath(fontPath).exists || !FS.analyzePath(fontVersion).exists ||
        FS.readFile(fontVersion, { encoding: "utf8" }) !== ZH_FONT_ASSET)) {
      const font = new Uint8Array(await (await fetchOk(`fonts/${ZH_FONT_ASSET}`)).arrayBuffer());
      FS.mkdirTree(fontPath.slice(0, fontPath.lastIndexOf("/")));
      FS.writeFile(fontPath, font);
      FS.writeFile(fontVersion, ZH_FONT_ASSET);
    }
  };

  const origBuildApp = buildAppFileSystem; // runs after IndexedDB sync, before Wine starts
  window.buildAppFileSystem = (callback) => origBuildApp(() =>
    prepareWine()
      .catch((e) => console.error("Wine setup failed; music or Chinese text may not work:", e))
      .finally(callback));

  // --- BGM bridge -------------------------------------------------------------
  // Boxedwine's web MIDI device drops all data, but the game still drives Wine's MCI
  // sequencer (open/seek/play/stop/close). Wine logs those calls with WINEDEBUG=+mci;
  // we mirror them onto pre-rendered recordings in bgm/.
  // ponytail: our audio runs on the browser clock, the game's sequencer on the emulated one;
  // they drift apart over a 20-minute track, which only matters if the game reacts to song end.
  const audio = new Audio();
  audio.preload = "auto";
  const devices = new Map(); // MCI device id -> track name
  let pendingTrack = null;
  let current = null; // { dev, track }
  let wantPlaying = false;

  const play = (dev) => {
    const track = devices.get(dev);
    if (!track) return;
    if (!current || current.track !== track) {
      audio.src = `bgm/${track}.mp3`;
    }
    current = { dev, track };
    wantPlaying = true;
    audio.play().catch(() => {}); // blocked until the first user gesture; retried below
  };
  const stop = (dev) => {
    if (current?.dev !== dev) return;
    wantPlaying = false;
    audio.pause();
  };

  const handlers = [
    [/MCI_Open lpstrElementName=L".*\\\\(\w+)\.MID"/i, (m) => { pendingTrack = m[1].toUpperCase(); }],
    [/MCI_Open wDevID=(\w+) .*dwRet=0\b/, (m) => {
      if (pendingTrack) devices.set(parseInt(m[1], 16), pendingTrack);
      pendingTrack = null;
    }],
    [/MCI_Open .*Failed/, () => { pendingTrack = null; }],
    [/mciSendCommandW \((\w+), MCI_PLAY,/, (m) => play(parseInt(m[1], 16))],
    [/mciSendCommandW \((\w+), MCI_SEEK,/, (m) => {
      if (current?.dev === parseInt(m[1], 16)) audio.currentTime = 0;
    }],
    [/mciSendCommandW \((\w+), MCI_(STOP|PAUSE),/, (m) => stop(parseInt(m[1], 16))],
    [/mciSendCommandW \((\w+), MCI_CLOSE,/, (m) => {
      const dev = parseInt(m[1], 16);
      stop(dev);
      if (current?.dev === dev) current = null;
      devices.delete(dev);
    }],
  ];

  const resume = () => { if (wantPlaying && audio.paused) audio.play().catch(() => {}); };
  addEventListener("pointerdown", resume, true);
  addEventListener("keydown", resume, true);

  const origPrint = Module.print;
  Module.print = (...args) => {
    const line = args.join(" ");
    if (!line.includes(":trace:")) return origPrint(line);
    for (const [re, fn] of handlers) {
      const m = re.exec(line);
      if (m) {
        console.debug("[bgm]", line);
        return fn(m);
      }
    }
    if (merged.has("winedebug")) origPrint(line); // traces the user asked for
  };

  window.vmBgm = { audio, devices }; // for debugging from the console
})();
