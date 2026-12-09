# PyRI Blockly Code Demo

A modified version of the Blockly Code demo, for designing and checking PyRI blocks. It loads the blocks of the
installed PyRI plugins, shows them in the toolbox, and shows the XML, JSON and Python for the workspace. The Python
comes from the sandbox's own Blockly compiler (`../../src/pyri/sandbox/blockly_js/pyri_blockly_compile.js`), so it is
the Python the sandbox would run.

To use, first restore the npm packages:

    npm install

Next, build blockly_blocks.js and blockly_toolbox.js, in an environment with pyri-common and the plugins installed:

    python build_pyri_blockly_json.py

Now serve the `pyri-sandbox` directory (the demo loads files from `../../src`), for example
`python -m http.server -d ../..`, and open `node/pyri_blockly_code_demo/index.html` in Chrome or Firefox.
