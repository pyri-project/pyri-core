
var editor = null

function loadEditor() {
    // Based on https://jsfiddle.net/developit/bwgkr6uq/ which just works but is based on unpkg.com.
    // Provided by loader.min.js.
    require.config({ paths: { 'vs': '/deps/monaco-editor/dev/vs' }});
    window.MonacoEnvironment = { getWorkerUrl: () => proxy };
    let proxy = URL.createObjectURL(new Blob([`
        self.MonacoEnvironment = {
            baseUrl: '/deps/monaco-editor/dev'
        };
    `], { type: 'text/javascript' }));
    require(["vs/editor/editor.main"], function () {
        editor = monaco.editor.create(document.getElementById('container'), {
            value: "",
            language: 'python',
            theme: 'vs-dark',
            automaticLayout: true,
            glyphMargin: true
        });
        executionDecorations = editor.createDecorationsCollection([]);
        // An edit clears an error or stop mark: its line may no longer mean the same code
        editor.onDidChangeModelContent(function () {
            if (executionKind === "error" || executionKind === "stopped") {
                setExecutionHighlight(null);
            }
        });
    });
}

function getValue()
{
    return editor.getModel().getValue()
}

function setValue(program_text)
{
    editor.getModel().setValue(program_text)
}

function editorReady()
{
    return editor !== null
}

function indentLines()
{
    editor.trigger('', 'editor.action.indentLines', null)
}

function outdentLines()
{
    editor.trigger('', 'editor.action.outdentLines', null)
}

function cursorRight()
{
    pos = editor.getPosition()
    pos.column = pos.column + 1
    editor.setPosition(pos)
}

function cursorLeft()
{
    pos = editor.getPosition()
    pos.column = pos.column - 1
    editor.setPosition(pos)
}

function cursorUp()
{
    pos = editor.getPosition()
    pos.lineNumber = pos.lineNumber - 1
    editor.setPosition(pos)
}

function cursorDown()
{
    pos = editor.getPosition()
    pos.lineNumber = pos.lineNumber + 1
    editor.setPosition(pos)
}


function replace()
{
    editor.trigger('',"editor.action.startFindReplaceAction",null)
}

function find()
{
    editor.trigger('',"actions.find",null)
}

function gotoline()
{
    editor.trigger('','editor.action.gotoLine')
}

function undo()
{
    editor.trigger('',"undo",null)
}

function redo()
{
    editor.trigger('',"redo",null)
}

function insertText(text)
{
    editor.trigger('keyboard', 'type', {text: text});
}

function deleteLeft()
{
    editor.trigger('keyboard', 'deleteLeft')
}

function deleteRight()
{
    editor.trigger('keyboard', 'deleteRight')
}

function deleteLine()
{
    editor.trigger('','editor.action.deleteLines')
}

function moveLineUp()
{
    editor.trigger('','editor.action.moveLinesUpAction')
}

function moveLineDown()
{
    editor.trigger('','editor.action.moveLinesDownAction')
}

function newline()
{
    editor.trigger('keyboard', 'type', {text: "\n"});
}

function selectMore()
{
    editor.trigger('','editor.action.smartSelect.expand')
}

function selectLess()
{
    editor.trigger('','editor.action.smartSelect.shrink')
}

function home()
{
    pos = editor.getPosition()
    // TODO: Find first non-whitespace character
    pos.column = 0
    editor.setPosition(pos)
}

function end()
{
    pos = editor.getPosition()
    // TODO: Find actual length of line
    pos.column = 10000
    editor.setPosition(pos)
}

function commentLine()
{
    editor.trigger('','editor.action.commentLine')
}

function removeCommentLine()
{
    editor.trigger('','editor.action.removeCommentLine')
}

$(document).ready(function() {
    loadEditor()
});

// The running procedure's position, from the sandbox's execution state
var executionDecorations = null
var executionKind = null
var executionLine = 0

// The overview ruler mark of each kind of line, a theme color
var EXECUTION_RULER_COLORS = {
    "pyri-exec-current": "editorOverviewRuler.warningForeground",
    "pyri-exec-caller": "editorOverviewRuler.infoForeground",
    "pyri-exec-error": "editorOverviewRuler.errorForeground",
    "pyri-exec-stopped": "editorOverviewRuler.infoForeground"
}

function _executionLineDecoration(line, className, glyphClassName, hover)
{
    var options = {
        isWholeLine: true,
        className: className,
        glyphMarginClassName: glyphClassName,
        overviewRuler: { color: { id: EXECUTION_RULER_COLORS[className] }, position: monaco.editor.OverviewRulerLane.Full }
    };
    if (hover) {
        options.hoverMessage = { value: hover };
        options.glyphMarginHoverMessage = { value: hover };
    }
    return { range: new monaco.Range(line, 1, line, 1), options: options };
}

// Highlight the running line. highlight is a JSON string (or null to clear):
// {"kind": "running" | "paused" | "error" | "stopped", "current": line, "callers": [lines], "message": text}
function setExecutionHighlight(highlight)
{
    if (editor === null || executionDecorations === null) {
        return;
    }
    var h = highlight ? (typeof highlight === "string" ? JSON.parse(highlight) : highlight) : null;
    if (!h || !h.kind || !h.current) {
        executionDecorations.clear();
        executionKind = null;
        executionLine = 0;
        return;
    }
    var lineCount = editor.getModel().getLineCount();
    var decorations = [];
    (h.callers || []).forEach(function (line) {
        if (line >= 1 && line <= lineCount) {
            decorations.push(_executionLineDecoration(line, "pyri-exec-caller", "pyri-exec-caller-glyph", null));
        }
    });
    var current = h.current;
    if (current >= 1 && current <= lineCount) {
        var cls = "pyri-exec-current";
        var hover = null;
        if (h.kind === "error") {
            cls = "pyri-exec-error";
            hover = h.message || "Error";
        } else if (h.kind === "stopped") {
            cls = "pyri-exec-stopped";
            hover = "Stopped";
        }
        decorations.push(_executionLineDecoration(current, cls, cls + "-glyph", hover));
    }
    executionDecorations.set(decorations);
    if (current !== executionLine && current >= 1 && current <= lineCount) {
        editor.revealLineInCenterIfOutsideViewport(current);
    }
    executionKind = h.kind;
    executionLine = current;
}

// The current execution highlight, for tests: {"kind", "line", "classes": {line: [class names]}}
function getExecutionHighlight()
{
    var classes = {};
    if (editor !== null) {
        editor.getModel().getAllDecorations().forEach(function (d) {
            var c = d.options.className;
            if (c && c.indexOf("pyri-exec-") === 0) {
                classes[d.range.startLineNumber] = classes[d.range.startLineNumber] || [];
                classes[d.range.startLineNumber].push(c);
            }
        });
    }
    return JSON.stringify({ kind: executionKind, line: executionLine, classes: classes });
}
