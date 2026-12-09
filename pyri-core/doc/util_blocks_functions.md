# Utility Blocks and Sandbox Functions

"Util" section in the Blockly toolbox. These functions and blocks are provided by the `pyri-common` package.

## proc_result_get

![](figures/blocks/proc_result_get.png)

    proc_result_get()

Return the current procedure result. This result is used
by the main program state machine to determine the next step.

Return (str): The current result. Default is `DEFAULT`

## proc_result_set

![](figures/blocks/proc_result_set.png)

    proc_result_set(result)

Set the current procedure result. This result is used
by the main program state machine to determine the next step.

Parameters:

* result (str): The new procedure result

## proc_last_result_get

    proc_last_result_get()

Return the result code of the last procedure this procedure called, like a process return code.
A called procedure's result is "SUCCESS" unless it set another one with proc_result_set.
See [user_modules.md](user_modules.md#procedures-calling-procedures).

Return (str): The result code, or None if this procedure hasn't called a procedure yet
