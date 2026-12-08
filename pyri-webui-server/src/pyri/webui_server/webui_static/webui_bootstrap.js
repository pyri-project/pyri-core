// Start the WebUI: load Pyodide and the browser wheels (both installed by pyri-webui-install and served by
// pyri-webui-server), then run webui_bootstrap.py

// How the WebUI static data directory differs from the installed packages (config.install_changes): the browser
// packages can be older than the server's, for example after an update without pyri-webui-install
let pyriInstallChanges = [];

// Show that the WebUI could not start: a message box over the loading screen with the error details (the stack
// trace), and buttons to copy the details and to reload. Drawn with plain DOM and loader.css, so it works whatever
// failed to load. Also called from Python (pyri.webui_browser) when the WebUI fails. message replaces the default
// explanation under the title.
function pyriShowLoadError(title, details, message) {
    console.error(title + "\n" + details);
    document.getElementById("pyri-load-error")?.remove();
    document.getElementById("loading_spinner")?.style.setProperty("display", "none");

    const box = document.createElement("div");
    box.id = "pyri-load-error";
    box.setAttribute("role", "alertdialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", "pyri-load-error-title");

    const heading = document.createElement("h2");
    heading.id = "pyri-load-error-title";
    heading.textContent = title;
    const text = document.createElement("p");
    text.textContent = message || ("The PyRI WebUI could not start. The details below show where the error " +
        "happened; the server logs may have more information.");
    const pre = document.createElement("pre");
    pre.className = "pyri-load-error-details";
    pre.textContent = details;

    // Stale browser packages are a likely cause, whatever the error says: say so first, with the fix
    let note = null;
    let noteText = "";
    if (pyriInstallChanges.length > 0) {
        note = document.createElement("div");
        note.className = "pyri-load-error-note";
        const p = document.createElement("p");
        p.textContent = "The WebUI's browser packages don't match the PyRI packages installed on the server, " +
            "which is a likely cause of this error. On the server, run pyri-webui-install, then restart " +
            "pyri-core and reload this page. The differences:";
        const list = document.createElement("ul");
        for (const change of pyriInstallChanges) {
            const item = document.createElement("li");
            item.textContent = change;
            list.append(item);
        }
        note.append(p, list);
        noteText = p.textContent + "\n  " + pyriInstallChanges.join("\n  ") + "\n\n";
    }

    const buttons = document.createElement("div");
    buttons.className = "pyri-load-error-buttons";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "Copy details";
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(title + "\n\n" + noteText + details);
            copy.textContent = "Copied";
        } catch (e) {
            // No clipboard access (not a secure context): select the text so it can be copied by hand
            const range = document.createRange();
            range.selectNodeContents(pre);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
        }
    });
    const reload = document.createElement("button");
    reload.type = "button";
    reload.textContent = "Reload";
    reload.addEventListener("click", () => {
        window.onbeforeunload = null;
        window.location.reload();
    });
    buttons.append(copy, reload);

    box.append(heading, text);
    if (note) {
        box.append(note);
    }
    box.append(pre, buttons);
    document.body.append(box);
    reload.focus();
}

// The details of an error: for a Python error the message is the Python traceback
function pyriErrorDetails(err) {
    if (err && err.name === "PythonError") {
        return err.message;
    }
    if (err instanceof Error) {
        return err.stack && err.stack.includes(err.message) ? err.stack : `${err.name}: ${err.message}\n${err.stack || ""}`;
    }
    return String(err);
}

async function pyriFetchOk(url, what) {
    const response = await fetch(url, {cache: "no-store"});
    if (!response.ok) {
        throw new Error(`Could not get ${what} from ${url}: HTTP ${response.status} ${response.statusText}`);
    }
    return response;
}

async function webui_bootstrap() {
    let step = "Loading the WebUI configuration";
    try {
        const config = await (await pyriFetchOk("/config", "the WebUI configuration")).json();
        pyriInstallChanges = Array.isArray(config.install_changes) ? config.install_changes : [];
        if (pyriInstallChanges.length > 0) {
            console.warn("The WebUI static data directory does not match the installed packages. Run " +
                         "pyri-webui-install on the server:\n  " + pyriInstallChanges.join("\n  "));
        }
        step = "Loading Pyodide";
        // packageBaseUrl: packages loaded by name come from the server too. Without it Pyodide downloads them from the
        // jsDelivr CDN, which the WebUI must not depend on.
        let pyodide = await loadPyodide({indexURL: "/pyodide/", packageBaseUrl: "/wheels/"});
        step = "Loading the Python packages";
        // The wheels include all the dependencies, so Pyodide does not need its package index. loadPackage does not
        // raise when a package fails to load, it reports it to errorCallback.
        const failed = [];
        await pyodide.loadPackage(config.wheels.map(w => "/wheels/" + encodeURIComponent(w)),
                                  {checkIntegrity: true, errorCallback: msg => { console.error(msg); failed.push(msg); }});
        if (failed.length > 0) {
            throw new Error(failed.join("\n"));
        }
        step = "Starting the WebUI";
        const webui_bootstrap_py = await (await pyriFetchOk("webui_bootstrap.py", "the WebUI startup script")).text();
        pyodide.globals.set("webui_config_json", JSON.stringify(config));
        await pyodide.runPythonAsync(webui_bootstrap_py);
    } catch (err) {
        pyriShowLoadError(`${step} failed`, pyriErrorDetails(err));
    }
}

webui_bootstrap();
