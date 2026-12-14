import RobotRaconteur as RR
import threading
from pyri.device_manager_client import DeviceManagerClient
from RobotRaconteurCompanion.Util.DateTimeUtil import DateTimeUtil
from RobotRaconteurCompanion.Util.UuidUtil import UuidUtil
import numpy as np
import uuid
import traceback
import time
from pyri.util.variable_storage import new_variable_definition
from pyri.util.procedures import ACTION_STATUS_RUNNING


class PyriProgramMaster:
    def __init__(self, device_manager, device_info=None, node: RR.RobotRaconteurNode = None):
        self._lock = threading.RLock()
        if node is None:
            self._node = RR.RobotRaconteurNode.s
        else:
            self._node = node
        self.device_info = device_info

        self._program_state = self._node.GetStructureType("tech.pyri.program_master.PyriProgramState")

        self._device_manager = device_manager
        self._device_manager.connect_device_type("tech.pyri.sandbox.PyriSandbox")
        self._device_manager.connect_device_type("tech.pyri.variable_storage.VariableStorage")
        self._device_manager.refresh_devices(5)

        self._refresh_counter = 0

        self._devices = dict()
        self._seqno = 0

        self._date_time_util = DateTimeUtil(self._node)
        self._uuid_util = UuidUtil(self._node)
        self._date_time_utc_type = self._node.GetPodDType("com.robotraconteur.datetime.DateTimeUTC")
        self._isoch_info = self._node.GetStructureType("com.robotraconteur.device.isoch.IsochInfo")
        self._consts = self._node.GetConstants("tech.pyri.program_master")
        self._flags = self._consts["PyriProgramStateFlags"]

        self._current_program = "main"
        self._current_step_id = self._zero_uuid()
        # The step names of the program last read, by step UUID: they name the current step in the state
        self._step_names = {}

        self._running = False
        self._stopped = True
        self._paused = False
        self._stepping = False
        self._error = False
        self._pause_requested = False

        self._procedure_gen = None
        self._procedure_result = None

        # At startup the variable storage may not be known yet: wait longer than the 1 s of the later calls
        try:
            self._read_program(5)
        except RR.RobotRaconteurException as e:
            # A new database has no program yet
            if "VariableNotFound" not in (e.errorname or ""):
                traceback.print_exc()
        except:
            traceback.print_exc()

        try:
            self._load_current_step(5)
        except:
            traceback.print_exc()

        # While a program runs, the variable program/program_master_running (tag system:program_running) exists: the
        # variable storage refuses to change the configuration then. A thread writes it, so the timer never waits
        self._running_cond = threading.Condition()
        self._running_wanted = False
        self._running_published = None  # Unknown: a previous run may have left the variable
        self._running_closed = False
        self._running_thread = threading.Thread(target=self._publish_running_thread, daemon=True)
        self._running_thread.start()

        # A step's procedure paused in the sandbox's debugger: shown in the state's extended, so clients don't show
        # it as running
        self._procedure_paused = False
        self._procedure_pause_reason = ""
        self._sandbox_state_closed = False
        self._sandbox_state_thread = threading.Thread(target=self._sandbox_state_thread_fn, daemon=True)
        self._sandbox_state_thread.start()

        self._timer = self._node.CreateTimer(0.1, self._timer_cb)
        self._timer.Start()

    def _zero_uuid(self):
        return self._uuid_util.UuidFromPyUuid(uuid.UUID(bytes=b"\x00" * 16))

    def RRServiceObjectInit(self, ctx, service_path):
        self._downsampler = RR.BroadcastDownsampler(ctx)
        self._downsampler.AddWireBroadcaster(self.program_state)
        self._downsampler.AddWireBroadcaster(self.device_clock_now)

    def _timer_cb(self, evt):
        with self._lock:
            self._seqno += 1

            s = self._program_state()

            s.ts = self._date_time_util.TimeSpec3Now()
            s.seqno = self._seqno

            if len(self._current_program) == 0:
                s.active_program = ""
                s.program_state_flags = self._flags["no_program_loaded"] | self._flags["error"]
            else:
                s.active_program = self._current_program
                flags = 0
                if self._running:
                    flags |= self._flags["running"]
                if self._stopped:
                    flags |= self._flags["stopped"]
                if self._paused:
                    flags |= self._flags["paused"]
                if self._stepping:
                    flags |= self._flags["stepping"]
                if self._error:
                    flags |= self._flags["error"]
                else:
                    flags |= self._flags["ready"]
                s.program_state_flags = flags

            s.current_step = self._current_step_id
            s.current_step_name = self._step_names.get(self._uuid_util.UuidToPyUuid(self._current_step_id), "")
            paused = bool(self._procedure_paused and self._procedure_gen is not None)
            s.extended = {
                "procedure_paused": RR.VarValue(np.array([paused], dtype=np.uint8), "uint8[]"),
                "procedure_pause_reason": RR.VarValue(self._procedure_pause_reason if paused else "", "string"),
            }

            # stop() leaves _running set with _stopped
            running = bool(self._running and not self._stopped)
            if running != self._running_wanted:
                with self._running_cond:
                    self._running_wanted = running
                    self._running_cond.notify_all()

            self.program_state.OutValue = s

    def _read_program(self, timeout=1):
        var_storage = self._device_manager.get_device_client("variable_storage", timeout)
        program = var_storage.getf_variable_value("program", self._current_program)
        assert program.datatype == "tech.pyri.program_master.PyriProgram", "Requested variable is not a program!"
        self._step_names = {self._uuid_util.UuidToPyUuid(s.step_id): s.step_name for s in program.data.steps}
        return program.data

    def _load_current_step(self, timeout=1):
        var_storage = self._device_manager.get_device_client("variable_storage", timeout)
        try:
            current_position_rr = var_storage.getf_variable_value("program", "program_master_current_step")
            self._current_step_id = self._uuid_util.UuidFromPyUuid(uuid.UUID(str(current_position_rr.data)))
        except:
            self._current_step_id = self._zero_uuid()
            try:
                var_storage.delete_variable("program", "program_master_current_step")
            except:
                pass
            return

    def _save_current_step(self):
        var_storage = self._device_manager.get_device_client("variable_storage", 1)
        if self._current_step_id == self._zero_uuid():
            try:
                var_storage.delete_variable("program", "program_master_current_step")
            except:
                pass
            return

        var_consts = self._node.GetConstants("tech.pyri.variable_storage", var_storage)
        variable_persistence = var_consts["VariablePersistence"]

        step_str = self._uuid_util.UuidToString(self._current_step_id)
        try:
            var_storage.delete_variable("program", "program_master_current_step")
        except RR.RobotRaconteurException as e:
            # No current step saved yet
            if "VariableNotFound" not in (e.errorname or ""):
                traceback.print_exc()
        except Exception:
            traceback.print_exc()
        var_storage.add_variable3(
            new_variable_definition(
                self._node,
                var_storage,
                "program",
                "program_master_current_step",
                "string",
                RR.VarValue(step_str, "string"),
                ["system:program_state"],
                persistence=variable_persistence["temporary"],
                doc="program state machine current step uuid",
            ),
            True,
        )

    def _clear_current_step(self):
        var_storage = self._device_manager.get_device_client("variable_storage", 1)
        self._current_step_id = self._zero_uuid()
        try:
            var_storage.delete_variable("program", "program_master_current_step")
        except:
            pass
        return

    def _find_current_step_ind(self, program):
        if self._current_step_id == self._zero_uuid():
            return 0
        u = self._uuid_util.UuidToPyUuid(self._current_step_id)
        for i in range(len(program.steps)):
            if u == self._uuid_util.UuidToPyUuid(program.steps[i].step_id):
                return i

        try:
            self._clear_current_step()
        except Exception:
            traceback.print_exc()

        raise RR.InvalidOperationException("Invalid step requested")

    def _move_next_step_next(self, step, program):
        current_ind = -1
        u = self._uuid_util.UuidToPyUuid(step.step_id)
        for i in range(len(program.steps)):
            if u == self._uuid_util.UuidToPyUuid(program.steps[i].step_id):
                current_ind = i
                break
        if current_ind == -1:
            self._error = True
            self._running = False
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False
            try:
                self._clear_current_step()
            except:
                pass
            return None

        if not current_ind + 1 < len(program.steps):
            self._error = False
            self._running = False
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False
            try:
                self._clear_current_step()
            except:
                pass
            return None

        step2 = program.steps[current_ind + 1]
        self._current_step_id = step2.step_id
        self._save_current_step()
        return step2

    def _move_next_step_jump(self, step, program, next_id):
        next_ind = -1
        u = self._uuid_util.UuidToPyUuid(next_id)
        for i in range(len(program.steps)):
            if u == self._uuid_util.UuidToPyUuid(program.steps[i].step_id):
                next_ind = i
                break
        if next_ind == -1:
            self._error = True
            self._running = False
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False
            try:
                self._clear_current_step()
            except:
                pass
            return None

        step2 = program.steps[next_ind]
        self._current_step_id = step2.step_id
        self._save_current_step()
        return step2

    def _move_next_step(self, step, res):

        program = self._read_program()

        if res is None:
            res = "DEFAULT"
        all_nxt = dict()
        for nxt1 in step.next:
            all_nxt[nxt1.result.lower()] = nxt1

        nxt = all_nxt.get(res.lower(), None)
        if nxt is None:
            if res.lower() == "error":
                self._error = True
                self._running = False
                self._paused = False
                self._stepping = False
                self._stopped = True
                self._pause_requested = False
                return None
            else:
                nxt = all_nxt.get("default", None)
                if nxt is None:
                    return self._move_next_step_next(step, program)

        if nxt.op_code == self._consts["PyriProgramStepNextOpCode"]["stop"]:
            self._error = False
            self._running = False
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False
            return None

        if nxt.op_code == self._consts["PyriProgramStepNextOpCode"]["error"]:
            self._error = True
            self._running = False
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False
            return None

        if nxt.op_code == self._consts["PyriProgramStepNextOpCode"]["next"]:
            return self._move_next_step_next(step, program)

        if nxt.op_code == self._consts["PyriProgramStepNextOpCode"]["jump"]:
            return self._move_next_step_jump(step, program, nxt.jump_target)

        assert False, "Invalid step opcode"

    def _move_and_run_next_step(self, step, res):
        step2 = self._move_next_step(step, res)
        if step2 is not None:
            self._node.PostToThreadPool(lambda: self._run_step(step2))

    def _run_step(self, step):
        try:

            def handler(res, err):
                with self._lock:
                    if self._procedure_gen is None:
                        return

                    if self._stopped:
                        gen = self._procedure_gen
                        self._procedure_gen = None
                        self._running = False
                        self._stepping = False
                        self._paused = False
                        if err is None:
                            try:
                                gen.AsyncAbort(lambda e: None)
                            except:
                                pass
                        return

                    if err and not isinstance(err, RR.StopIterationException):
                        self._error = True
                        self._running = False
                        self._paused = False
                        self._stepping = False
                        self._stopped = True
                        self._pause_requested = False
                        self._procedure_gen = None
                        self._move_and_run_next_step(step, "ERROR")
                        return

                    if res is not None:
                        # The first status (running) only gives the run number: the next one has the result
                        if res.action_status != ACTION_STATUS_RUNNING:
                            self._procedure_result = res.result_code
                        self._procedure_gen.AsyncNext(None, handler)
                        return

                    if self._stepping:
                        self._running = False
                        self._paused = True
                        self._stepping = False
                        self._stopped = False
                        self._pause_requested = False
                        self._procedure_gen = None
                        self._move_next_step(step, self._procedure_result)
                        return

                    if self._pause_requested:
                        self._running = False
                        self._stepping = False
                        self._pause_requested = False
                        self._procedure_gen = None
                        if not self._stopped:
                            self._paused = True
                        else:
                            self._paused = False
                            return
                        self._move_next_step(step, self._procedure_result)
                        return

                    if self._running:
                        self._move_and_run_next_step(step, self._procedure_result)
                        return

            sandbox = self._device_manager.get_device_client("sandbox", 1)

            gen = sandbox.execute_procedure(step.procedure_name, step.procedure_args)
            gen.AsyncNext(None, handler)
            self._procedure_result = None
            self._procedure_gen = gen
        except:
            self._error = True
            self._running = False
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False

            traceback.print_exc()

            raise

    def load_program(self, program_name):
        """Make program_name (a variable in the "program" device of the variable storage) the active program, and
        clear the step pointer"""
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Cannot load program while running or stepping")
            prev_program = self._current_program
            self._current_program = program_name
            try:
                self._read_program()
            except Exception as e:
                self._current_program = prev_program
                raise RR.InvalidArgumentException(f'Could not load program "{program_name}": {e}')
            self._clear_current_step()
            self._stopped = True
            self._paused = False
            self._pause_requested = False
            self._error = False

    def reload_program(self):
        """Check that the active program can be read after it was changed. The step pointer is cleared if its step
        is no longer in the program."""
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Cannot reload program while running or stepping")
            program = self._read_program()
            current = self._uuid_util.UuidToPyUuid(self._current_step_id)
            if not any(current == self._uuid_util.UuidToPyUuid(s.step_id) for s in program.steps):
                self._clear_current_step()

    def clear_step_pointer(self):
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Cannot clear step pointer while running or stepping")
            if self._error:
                raise RR.InvalidOperationException("Errors must be cleared before clearing step pointer")
            self._clear_current_step()
            self._stopped = True
            self._paused = False
            self._pause_requested = False
            self._error = False

    def setf_step_pointer(self, step_uuid):
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Cannot move step pointer while running or stepping")

            if self._error:
                raise RR.InvalidOperationException("Errors must be cleared before moving step pointer")
            program = self._read_program()
            u = self._uuid_util.UuidToPyUuid(step_uuid)
            found = False
            for i in range(len(program.steps)):
                if u == self._uuid_util.UuidToPyUuid(program.steps[i].step_id):
                    found = True

            if not found:
                raise RR.InvalidArgumentException("Invalid step uuid")

            self._current_step_id = step_uuid
            self._save_current_step()
            self._stopped = False
            self._paused = True
            self._pause_requested = False
            self._error = False

    def setf_step_pointer_by_name(self, step_name):
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Cannot move step pointer while running or stepping")

            if self._error:
                raise RR.InvalidOperationException("Errors must be cleared before moving step pointer")
            program = self._read_program()
            u = None
            for i in range(len(program.steps)):
                if step_name == program.steps[i].step_name:
                    u = program.steps[i].step_id

            if u is None:
                raise RR.InvalidArgumentException("Invalid step name")

            self._current_step_id = u
            self._save_current_step()

    def run(self):
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Already running")

            if self._error:
                raise RR.InvalidOperationException("Errors must be cleared before running")

            program = self._read_program()

            step_ind = self._find_current_step_ind(program)
            step = program.steps[step_ind]
            self._running = True
            self._paused = False
            self._stepping = False
            self._stopped = False
            self._pause_requested = False

            self._run_step(step)

    def stop(self):
        with self._lock:
            if self._stopped or self._error:
                return
            self._running = True
            self._paused = False
            self._stepping = False
            self._stopped = True
            self._pause_requested = False

            if self._procedure_gen:
                try:
                    self._procedure_gen.AsyncAbort(lambda e: None)
                except:
                    traceback.print_exc()

    def pause(self):
        with self._lock:
            if self._stopped or self._error:
                return
            if self._procedure_gen is None:
                self._paused = True
                self._paused_requested = False
            else:
                self._pause_requested = True

    def step_one(self):
        with self._lock:
            if self._running or self._stepping:
                raise RR.InvalidOperationException("Already running")

            if self._error:
                raise RR.InvalidOperationException("Errors must be cleared before stepping")

            program = self._read_program()

            step_ind = self._find_current_step_ind(program)
            step = program.steps[step_ind]
            self._running = False
            self._paused = False
            self._stepping = True
            self._stopped = False
            self._pause_requested = False

            self._run_step(step)

    def clear_errors(self):
        with self._lock:
            if not (self._stopped or self._paused):
                raise RR.InvalidOperationException("Program must be stopped to clear errors")
            self._error = False

    def _publish_running_thread(self):
        while True:
            with self._running_cond:
                while not self._running_closed and self._running_wanted == self._running_published:
                    self._running_cond.wait()
                if self._running_closed:
                    return
                wanted = self._running_wanted
            try:
                self._publish_running(wanted)
                self._running_published = wanted
            except Exception:
                traceback.print_exc()
                with self._running_cond:
                    self._running_cond.wait(1)

    def _publish_running(self, running):
        var_storage = self._device_manager.get_device_client("variable_storage", 1)
        if not running:
            try:
                var_storage.delete_variable("program", "program_master_running")
            except RR.RobotRaconteurException as e:
                if "VariableNotFound" not in (e.errorname or ""):
                    raise
            return
        var_consts = self._node.GetConstants("tech.pyri.variable_storage", var_storage)
        var_storage.add_variable3(
            new_variable_definition(
                self._node,
                var_storage,
                "program",
                "program_master_running",
                "string",
                RR.VarValue(self._current_program, "string"),
                ["system:program_running"],
                persistence=var_consts["VariablePersistence"]["temporary"],
                doc="Exists while the program master runs a program: the configuration can't change then",
            ),
            True,
        )

    def _sandbox_state_thread_fn(self):
        """Follow the sandbox's execution state (getf_execution_state): is the running step's procedure paused?"""
        paused_code = None
        while not self._sandbox_state_closed:
            gen = None
            try:
                sandbox = self._device_manager.get_device_client("sandbox", 1)
                if not hasattr(sandbox, "getf_execution_state"):
                    time.sleep(30)  # An older sandbox
                    continue
                if paused_code is None:
                    paused_code = self._node.GetConstants("tech.pyri.sandbox", sandbox)["ProcedureRunStateCode"][
                        "paused"
                    ]
                gen = sandbox.getf_execution_state()
                while not self._sandbox_state_closed:
                    st = gen.Next()
                    with self._lock:
                        self._procedure_paused = st.run_state == paused_code
                        self._procedure_pause_reason = st.pause_reason if self._procedure_paused else ""
            except RR.StopIterationException:
                pass
            except Exception:
                with self._lock:
                    self._procedure_paused = False
                time.sleep(1)
            finally:
                if gen is not None:
                    try:
                        gen.Close()
                    except Exception:
                        pass

    def close(self):
        self._sandbox_state_closed = True
        with self._running_cond:
            self._running_closed = True
            self._running_cond.notify_all()

    @property
    def isoch_downsample(self):
        return self._downsampler.GetClientDownsample(RR.ServerEndpoint.GetCurrentEndpoint())

    @isoch_downsample.setter
    def isoch_downsample(self, value):
        return self._downsampler.SetClientDownsample(RR.ServerEndpoint.GetCurrentEndpoint(), value)

    @property
    def isoch_info(self):
        ret = self._isoch_info()
        ret.update_rate = self._fps
        ret.max_downsample = 100
        ret.isoch_epoch = np.zeros((1,), dtype=self._date_time_utc_type)
