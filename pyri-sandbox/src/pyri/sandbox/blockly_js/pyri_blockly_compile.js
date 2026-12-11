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
})();
