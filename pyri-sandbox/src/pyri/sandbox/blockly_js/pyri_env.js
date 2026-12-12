// The parts of a browser or Node.js environment that Blockly needs and QuickJS does not have. Loaded first by
// blockly_compiler.py, before the xmldom modules and Blockly.

'use strict';

// No event loop: setTimeout callbacks are queued, and run by __pyri_drain_timers() after each compile. Blockly only
// uses timers to fire workspace events, which the compiler turns off.
globalThis.__pyri_timers = [];
globalThis.setTimeout = function (fn, ms, ...args) {
    __pyri_timers.push(() => fn(...args));
    return __pyri_timers.length;
};
globalThis.clearTimeout = function (id) {
    if (id > 0 && id <= __pyri_timers.length) {
        __pyri_timers[id - 1] = () => {};
    }
};
globalThis.__pyri_drain_timers = function () {
    const timers = __pyri_timers;
    globalThis.__pyri_timers = [];
    timers.forEach((t) => t());
};

// QuickJS has no Intl. Blockly only uses new Intl.Collator(undefined, {sensitivity: "base"}).compare() to compare
// variable names ignoring case and accents.
// Blockly warns (console.warn) about values it ignores, such as an invalid dropdown value: keep the messages, for
// the checks of pyri_check_compile
globalThis.__pyri_console_messages = [];
if (typeof globalThis.console === 'undefined') {
    const keep = function (...args) {
        globalThis.__pyri_console_messages.push(args.map((a) => String(a)).join(' '));
    };
    globalThis.console = { log: keep, info: keep, warn: keep, error: keep, debug: keep };
}

if (typeof globalThis.Intl === 'undefined') {
    globalThis.Intl = {
        Collator: class {
            constructor(locales, options) {
                this.options = options || {};
            }
            static _key(s) {
                return String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
            }
            compare(a, b) {
                const x = Intl.Collator._key(a);
                const y = Intl.Collator._key(b);
                return x < y ? -1 : x > y ? 1 : 0;
            }
        },
    };
}

// A minimal CommonJS module system for the vendored @xmldom/xmldom modules: blockly_compiler.py wraps each module in
// __pyri_define_module(name, function (module, exports, require) {...}).
globalThis.__pyri_module_defs = {};
globalThis.__pyri_module_cache = {};
globalThis.__pyri_define_module = function (name, fn) {
    __pyri_module_defs[name] = fn;
};
globalThis.__pyri_require = function (name) {
    name = name.replace(/^\.\//, '').replace(/\.js$/, '');
    if (!(name in __pyri_module_cache)) {
        if (!(name in __pyri_module_defs)) {
            throw new Error('Module not found: ' + name);
        }
        const module = { exports: {} };
        __pyri_module_cache[name] = module;
        __pyri_module_defs[name](module, module.exports, __pyri_require);
    }
    return __pyri_module_cache[name].exports;
};
