// The PyRI Blockly compiler: compiles a Blockly procedure (JSON serialization) to Python with Blockly's Python
// generator. Runs in QuickJS (see blockly_compiler.py), loaded after pyri_env.js, the xmldom modules and Blockly.
//
// blockly_compiler.py calls:
//   pyri_load_blocks(blocks_json)  define the PyRI blocks (from pyri.plugins.blockly) and their Python generators
//   pyri_compile(src_json)         compile a procedure, returns the Python source

'use strict';

(function () {
    // Blockly's XML functions (used for shadow blocks and mutations) need a DOM implementation
    const xmldom = __pyri_require('index');
    Blockly.utils.xml.injectDependencies({
        document: new xmldom.DOMImplementation().createDocument(null, null),
        DOMParser: xmldom.DOMParser,
        XMLSerializer: xmldom.XMLSerializer,
    });

    const generator = python.pythonGenerator;
    const Order = python.Order;

    // Compatibility with generators written for Blockly 8 and earlier (the python_generator of a PyRI block):
    // Blockly.Python.ORDER_* constants. Blockly.Python is the generator, set by python_compressed.js.
    for (const [name, value] of Object.entries(Order)) {
        if (!(('ORDER_' + name) in generator)) {
            generator['ORDER_' + name] = value;
        }
    }

    // PyRI procedures are functions: leave out the module level variable declarations and the global statements
    generator.finish = function (code) {
        const imports = [];
        const definitions = [];
        for (const name in this.definitions_) {
            if (name === 'variables') {
                continue;
            }
            const def = this.definitions_[name].replace(/^\s*global\s+.*$/m, '');
            if (def.match(/^(from\s+\S+\s+)?import\s+\S+/)) {
                imports.push(def);
            } else {
                definitions.push(def);
            }
        }
        // Clean up temporary data
        delete this.definitions_;
        delete this.functionNames_;
        this.isInitialized = false;
        this.nameDB_.reset();
        const allDefs = definitions.join('\n\n');
        return allDefs.replace(/\n\n+/g, '\n\n').replace(/\n*$/, '\n\n\n') + code;
    };

    // The Python for a block that calls a sandbox function
    function sandboxFunctionGenerator(b, block, gen) {
        const blockFields = {};
        if (b.blockly_json.args0) {
            b.blockly_json.args0.forEach((f) => {
                blockFields[f.name] = f.type;
            });
        }

        let sandboxName = b.sandbox_function_name;
        if (!sandboxName) {
            if (!b.sandbox_function_name_selector) {
                throw new Error('No sandbox function specified for block ' + b.name);
            }
            const selectedOp = block.getFieldValue(b.sandbox_function_name_selector.selector_field);
            sandboxName = b.sandbox_function_name_selector.sandbox_function_names[selectedOp];
        }

        const pythonArgs = [];
        if (b.sandbox_function_arguments) {
            b.sandbox_function_arguments.forEach((a) => {
                if (blockFields[a.blockly_arg_name].startsWith('input')) {
                    pythonArgs.push(gen.valueToCode(block, a.blockly_arg_name, Order.ATOMIC));
                    return;
                }
                const value = block.getFieldValue(a.blockly_arg_name);
                switch (a.arg_interpretation) {
                    case 'code':
                        pythonArgs.push(gen.valueToCode(block, a.blockly_arg_name, Order.ATOMIC));
                        break;
                    case 'int':
                        pythonArgs.push('int(' + value + ')');
                        break;
                    case 'float':
                        pythonArgs.push('float(' + value + ')');
                        break;
                    case 'bool':
                        pythonArgs.push(value.toUpperCase() == 'TRUE' ? 'True' : 'False');
                        break;
                    default:
                        pythonArgs.push('"' + value + '"');
                        break;
                }
            });
        }

        const code = sandboxName + '(' + pythonArgs.join(', ') + ')';
        if (b.blockly_json.output === undefined) {
            return code + '\n';
        }
        return [code, Order.NONE];
    }

    // The WebUI's name picker field (pick_field in pyri.plugins.blockly) compiles as the text field it is
    if (!Blockly.registry.hasItem(Blockly.registry.Type.FIELD, 'field_pyri_name')) {
        Blockly.fieldRegistry.register('field_pyri_name', Blockly.FieldTextInput);
    }

    function loadBlock(b) {
        const name = (b.blockly_json && b.blockly_json.type) || b.name;
        try {
            Blockly.common.defineBlocksWithJsonArray([b.blockly_json]);
        } catch (e) {
            e.message = 'Error loading block definition "' + name + '": ' + e.message;
            throw e;
        }

        try {
            if (b.sandbox_function_name || b.sandbox_function_name_selector) {
                generator.forBlock[b.name] = (block, gen) => sandboxFunctionGenerator(b, block, gen);
            } else if (b.python_generator !== undefined && b.python_generator !== null) {
                // The generator is JavaScript from the block's plugin. Blockly 8 style generators take only the
                // block and use Blockly.Python, which still works.
                const fn = (0, eval)(b.python_generator);
                if (fn !== undefined && fn !== null) {
                    generator.forBlock[b.name] = fn;
                }
            }
        } catch (e) {
            e.message = 'Error loading block generator "' + name + '": ' + e.message;
            throw e;
        }
    }

    globalThis.pyri_load_blocks = function (blocksJson) {
        JSON.parse(blocksJson).forEach(loadBlock);
    };

    // statementMarkers: wrap each statement block in _begin_blockly_statement_('<block id>') and
    // _end_blockly_statement_('<block id>') calls, so the sandbox knows which block is running. They mean "current
    // block", not a strict pairing: break, continue and return leave a block without its end call.
    //
    // withNames: return JSON text {"code": ..., "variables": {python_name: blockly_name}}, the Python name each
    // workspace variable got (the generator renames names with spaces, reserved words and collisions), for the
    // debugger's variables view.
    globalThis.pyri_compile = function (srcJson, statementMarkers, withNames) {
        Blockly.Events.disable();
        const workspace = new Blockly.Workspace();
        if (statementMarkers) {
            generator.STATEMENT_PREFIX = '_begin_blockly_statement_(%1)\n';
            generator.STATEMENT_SUFFIX = '_end_blockly_statement_(%1)\n';
        }
        const finish = generator.finish;
        const variables = {};
        if (withNames) {
            // The names, before finish resets the name database
            generator.finish = function (code) {
                const all = workspace.getVariableMap ? workspace.getVariableMap().getAllVariables()
                    : workspace.getAllVariables();
                for (const v of all) {
                    const name = v.getName ? v.getName() : v.name;
                    variables[this.nameDB_.getName(v.getId(), Blockly.Names.NameType.VARIABLE)] = name;
                }
                return finish.call(this, code);
            };
        }
        try {
            Blockly.serialization.workspaces.load(JSON.parse(srcJson), workspace);
            const code = generator.workspaceToCode(workspace);
            return withNames ? JSON.stringify({ code: code, variables: variables }) : code;
        } finally {
            generator.finish = finish;
            generator.STATEMENT_PREFIX = null;
            generator.STATEMENT_SUFFIX = null;
            workspace.dispose();
            Blockly.Events.enable();
            __pyri_drain_timers();
        }
    };
    // --- Checking a procedure, and the block catalog (for pyri-mcp)

    function fieldKind(f) {
        // FieldVariable is a FieldDropdown
        if (f instanceof Blockly.FieldVariable) return 'variable';
        if (f instanceof Blockly.FieldDropdown) return 'dropdown';
        if (f instanceof Blockly.FieldCheckbox) return 'checkbox';
        if (f instanceof Blockly.FieldNumber) return 'number';
        if (f instanceof Blockly.FieldTextInput) return 'text';
        if (f instanceof Blockly.FieldLabel) return 'label';
        return 'other';
    }

    function inputKind(input) {
        const t = Blockly.inputs.inputTypes;
        if (input.type === t.VALUE) return 'value';
        if (input.type === t.STATEMENT) return 'statement';
        return 'dummy';
    }

    function dropdownValues(f) {
        try {
            return f.getOptions(false).map((o) => o[1]);
        } catch (e) {
            return null;
        }
    }

    // Problems the loading leaves unsaid: fields the block doesn't have (Blockly ignores them), dropdown values it
    // doesn't have, inputs it doesn't have, blocks that didn't connect. Warnings: empty value inputs
    function checkBlock(workspace, state, problems, warnings) {
        if (!state || typeof state !== 'object') return;
        const where = 'block ' + JSON.stringify(state.id) + ' (' + state.type + ')';
        const block = workspace.getBlockById(state.id);
        if (!block) {
            problems.push(where + ': it was not loaded');
            return;
        }
        const fields = state.fields || {};
        for (const name of Object.keys(fields)) {
            const f = block.getField(name);
            if (!f) {
                const names = [];
                block.inputList.forEach((i) => i.fieldRow.forEach((ff) => { if (ff.name) names.push(ff.name); }));
                problems.push(where + ': it has no field ' + name + (names.length ? '; its fields are ' + names.join(', ') : '; it has no fields'));
                continue;
            }
            if (f instanceof Blockly.FieldDropdown && !(f instanceof Blockly.FieldVariable)) {
                const values = dropdownValues(f);
                if (values && !values.includes(fields[name])) {
                    problems.push(where + ': ' + name + ' is ' + JSON.stringify(fields[name]) + ', not one of ' + JSON.stringify(values));
                }
            } else if (f instanceof Blockly.FieldNumber) {
                if (typeof fields[name] !== 'number' && isNaN(Number(fields[name]))) {
                    problems.push(where + ': ' + name + ' must be a number, not ' + JSON.stringify(fields[name]));
                } else if (Number(f.getValue()) !== Number(fields[name])) {
                    // Rounded to the field's precision, or kept in its range
                    warnings.push(where + ': ' + name + ' ' + JSON.stringify(fields[name]) + ' became ' + JSON.stringify(f.getValue()));
                }
            }
        }
        const inputs = state.inputs || {};
        for (const name of Object.keys(inputs)) {
            const input = block.getInput(name);
            if (!input) {
                const names = block.inputList.filter((i) => i.name && inputKind(i) !== 'dummy').map((i) => i.name);
                problems.push(where + ': it has no input ' + name + (names.length ? '; its inputs are ' + names.join(', ') : '; it has no inputs'));
                continue;
            }
            const child = inputs[name].block || inputs[name].shadow;
            if (!child) continue;
            const childBlock = workspace.getBlockById(child.id);
            if (!childBlock || childBlock.getParent() !== block) {
                problems.push(where + ': ' + child.type + ' does not fit in its ' + inputKind(input) + ' input ' + name);
                continue;
            }
            checkBlock(workspace, child, problems, warnings);
        }
        block.inputList.forEach((i) => {
            if (inputKind(i) === 'value' && i.connection && !i.connection.targetBlock()) {
                warnings.push(where + ': its input ' + i.name + ' is empty');
            }
        });
        if (state.next && state.next.block) {
            checkBlock(workspace, state.next.block, problems, warnings);
        }
    }

    function blockWhere(state) {
        return 'block ' + JSON.stringify(state.id) + ' (' + state.type + ')';
    }

    function fieldNames(block) {
        const names = [];
        block.inputList.forEach((i) => i.fieldRow.forEach((f) => { if (f.name) names.push(f.name); }));
        return names;
    }

    function inputNames(block) {
        return block.inputList.filter((i) => i.name && inputKind(i) !== 'dummy').map((i) => i.name);
    }

    // Before loading: each block's type, fields and inputs, on a new block of its type (Blockly would throw on the
    // first missing input, and ignore unknown fields)
    function precheckBlock(workspace, state, problems) {
        if (!state || typeof state !== 'object') return;
        const where = blockWhere(state);
        if (!state.type || !Blockly.Blocks[state.type]) {
            problems.push(where + ': there is no block type ' + JSON.stringify(state.type));
            return;
        }
        let block = null;
        try {
            block = workspace.newBlock(state.type);
            if (state.extraState !== undefined && state.extraState !== null) {
                if (block.loadExtraState) {
                    block.loadExtraState(state.extraState);
                } else if (block.domToMutation && typeof state.extraState === 'string') {
                    block.domToMutation(Blockly.utils.xml.textToDom(state.extraState));
                }
            }
        } catch (e) {
            problems.push(where + ': ' + String(e && e.message ? e.message : e));
            return;
        }
        try {
            for (const name of Object.keys(state.fields || {})) {
                if (!block.getField(name)) {
                    const names = fieldNames(block);
                    problems.push(where + ': it has no field ' + name + (names.length ? '; its fields are ' + names.join(', ') : '; it has no fields'));
                }
            }
            const inputs = state.inputs || {};
            for (const name of Object.keys(inputs)) {
                const input = block.getInput(name);
                if (!input || inputKind(input) === 'dummy') {
                    const names = inputNames(block);
                    problems.push(where + ': it has no input ' + name + (names.length ? '; its inputs are ' + names.join(', ') : '; it has no inputs'));
                    continue;
                }
                const child = inputs[name] && (inputs[name].block || inputs[name].shadow);
                if (child) {
                    const kind = inputKind(input);
                    const isStatement = !!(child.next) || (Blockly.Blocks[child.type] && precheckIsStatement(workspace, child.type));
                    if (kind === 'value' && isStatement) {
                        problems.push(where + ': its input ' + name + ' takes a value block, not the statement block ' + child.type);
                    } else if (kind === 'statement' && !isStatement && Blockly.Blocks[child.type]) {
                        problems.push(where + ': its input ' + name + ' takes statement blocks, not the value block ' + child.type);
                    }
                    precheckBlock(workspace, child, problems);
                }
            }
            if (state.next && state.next.block) {
                if (!block.nextConnection) {
                    problems.push(where + ': it is a value block: no block can follow it');
                }
                precheckBlock(workspace, state.next.block, problems);
            }
        } finally {
            block.dispose(false);
        }
    }

    const statementTypes = {};
    function precheckIsStatement(workspace, type) {
        if (!(type in statementTypes)) {
            const b = workspace.newBlock(type);
            statementTypes[type] = !b.outputConnection;
            b.dispose(false);
        }
        return statementTypes[type];
    }

    // Load and compile a procedure, and say what is wrong: JSON text {code (null if it can't be loaded), problems,
    // warnings, saved (the workspace as Blockly saves it)}. Block ids name the blocks in the messages.
    globalThis.pyri_check_compile = function (srcJson) {
        Blockly.Events.disable();
        const workspace = new Blockly.Workspace();
        const problems = [];
        const warnings = [];
        let code = null;
        let saved = null;
        try {
            const src = JSON.parse(srcJson);
            const scratch = new Blockly.Workspace();
            try {
                ((src.blocks || {}).blocks || []).forEach((b) => precheckBlock(scratch, b, problems));
            } finally {
                scratch.dispose();
            }
            if (problems.length) {
                return JSON.stringify({ code: null, problems: problems, warnings: warnings, saved: null });
            }
            try {
                Blockly.serialization.workspaces.load(src, workspace);
            } catch (e) {
                problems.push(String(e && e.message ? e.message : e));
                return JSON.stringify({ code: null, problems: problems, warnings: warnings });
            }
            ((src.blocks || {}).blocks || []).forEach((b) => checkBlock(workspace, b, problems, warnings));
            saved = Blockly.serialization.workspaces.save(workspace);
            code = generator.workspaceToCode(workspace);
        } catch (e) {
            problems.push(String(e && e.message ? e.message : e));
        } finally {
            workspace.dispose();
            Blockly.Events.enable();
            __pyri_drain_timers();
        }
        return JSON.stringify({ code: code, problems: problems, warnings: warnings, saved: saved });
    };

    // The fields and inputs of each block type: JSON text [{type, output, statement, text, tooltip, fields, inputs}]
    globalThis.pyri_block_catalog = function (typesJson) {
        Blockly.Events.disable();
        const workspace = new Blockly.Workspace();
        const ret = [];
        try {
            for (const type of JSON.parse(typesJson)) {
                let b;
                try {
                    b = workspace.newBlock(type);
                } catch (e) {
                    continue;
                }
                const info = {
                    type: type,
                    output: !!b.outputConnection,
                    output_check: b.outputConnection ? b.outputConnection.getCheck() : null,
                    statement: !!(b.previousConnection || b.nextConnection),
                    text: b.toString(),
                    tooltip: '',
                    fields: [],
                    inputs: [],
                };
                try {
                    const t = typeof b.tooltip === 'function' ? b.tooltip() : b.tooltip;
                    info.tooltip = typeof t === 'string' ? t : '';
                } catch (e) {
                    info.tooltip = '';
                }
                b.inputList.forEach((input) => {
                    input.fieldRow.forEach((f) => {
                        if (!f.name) return;
                        const fi = { name: f.name, kind: fieldKind(f) };
                        if (fi.kind === 'dropdown') fi.options = dropdownValues(f);
                        try {
                            const v = f.getValue();
                            if (v !== null && v !== undefined && !(f instanceof Blockly.FieldVariable)) fi.default = v;
                        } catch (e) {
                            // no default
                        }
                        info.fields.push(fi);
                    });
                    const kind = inputKind(input);
                    if (kind !== 'dummy' && input.name) {
                        const ii = { name: input.name, kind: kind };
                        const check = input.connection ? input.connection.getCheck() : null;
                        if (check) ii.check = check;
                        info.inputs.push(ii);
                    }
                });
                ret.push(info);
                b.dispose(false);
            }
        } finally {
            workspace.dispose();
            Blockly.Events.enable();
            __pyri_drain_timers();
        }
        return JSON.stringify(ret);
    };
})();
