// pyri_blockly_compile.js (the sandbox's Blockly compiler) is written for QuickJS, where pyri_env.js provides these
// two globals. In the browser, Blockly can use the page's own DOM, and there are no timers to drain.
'use strict';

globalThis.__pyri_require = function (name) {
    return {
        // new DOMImplementation().createDocument() gives the page's document, which is Blockly's default
        DOMImplementation: function () {
            return { createDocument: () => document };
        },
        DOMParser: DOMParser,
        XMLSerializer: XMLSerializer,
    };
};

globalThis.__pyri_drain_timers = function () {};
