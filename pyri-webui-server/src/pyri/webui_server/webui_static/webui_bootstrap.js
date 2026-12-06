// Start the WebUI: load Pyodide and the browser wheels (both installed by pyri-webui-install and served by
// pyri-webui-server), then run webui_bootstrap.py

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

    const buttons = document.createElement("div");
    buttons.className = "pyri-load-error-buttons";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "Copy details";
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(title + "\n\n" + details);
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

    box.append(heading, text, pre, buttons);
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
