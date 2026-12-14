from pyri.plugins.sandbox_functions import PyriSandboxFunctionsPluginFactory
from pyri.sandbox_context import PyriSandboxContext
import numpy as np
import time
import copy
import RobotRaconteur as RR

import general_robotics_toolbox as rox
import json

from RobotRaconteurCompanion.Util.GeometryUtil import GeometryUtil
import re
from pyri.util.variable_storage import new_variable_definition


def util_copy(var):
    """
    Copy a local variable value

    Parameters:

    * var (Any): Variable to copy
    """

    # TODO: Restrict which objects can be copied?
    return copy.deepcopy(var)


def time_wait_for_completion(nickname: str, timeout: float):
    """
    Wait for an asynchronous operation to complete for specified
    device. Raises an error if timeout expires before completion, or
    if the operation failed.

    If an operation on any device fails, the operations on the other
    devices are stopped too. Operations still running when the
    procedure ends are stopped.

    Parameters:

    * nickname (str): Name of the device to wait for completion
    * timeout (float): Wait timeout in seconds
    """
    PyriSandboxContext.action_runner.wait_for_completion(nickname, timeout)


def time_wait_for_completion_all(timeout: float):
    """
    Wait for all asynchronous operations on all devices to complete.
    Raises an error if timeout expires before completion, or if an
    operation failed.

    If an operation on any device fails, the operations on the other
    devices are stopped too. Operations still running when the
    procedure ends are stopped.

    Parameters:

    * timeout (float): Wait timeout in seconds

    """
    PyriSandboxContext.action_runner.wait_for_completion_all(timeout)


def time_wait(seconds: float):
    """
    Wait for a specified time in seconds. Stopping the procedure ends the
    wait at once. Pausing it in the debugger pauses the wait: the time
    paused doesn't count.

    Parameters:

    * seconds (float) Time to wait in seconds

    """
    action_runner = PyriSandboxContext.action_runner
    if action_runner is None:
        time.sleep(seconds)
        return
    # Wakes when the procedure is stopped or paused
    action_runner.sleep(seconds)


def linalg_vector(string_vector: str):
    """
    Create a new vector from a formatted string.

    Parameters:

    * string_vector (str): Vector in string format

    Return (array): The parsed array
    """
    return np.fromstring(string_vector, sep=",").tolist()


def linalg_matrix(string_matrix: str):
    """
    Create a new matrix from formatted string

    Parameters:

    * string_matrix (str): Matrix in string format

    Return (matrix): The parsed matrix
    """

    matrix_list = json.loads(string_matrix)
    matrix_np = np.array(matrix_list, dtype=np.float64)
    assert matrix_np.ndim == 1 or matrix_np.ndim == 2, "Matrix must be 1 or 2 dimensionsal"
    return matrix_np


def linalg_fill_vector(length, value):
    """
    Create a new vector filled with specified value

    Parameters:

    * length (int): Length of new vector
    * value (number): The value to fill array

    Return (array): The filled vector
    """

    return np.full((length), value, dtype=np.float64)


def linalg_fill_matrix(m, n, value):
    """
    Create a new matrix filled with specified value

    Parameters:

    * m (int): Number of rows of new matrix
    * n (int): Number of columns of new matrix
    * value (number): The value to fill matrix

    Return (matrix): The filled matrix
    """

    return np.full((m, n), value, dtype=np.float64)


def linalg_matrix_transpose(matrix):
    """
    Compute transpose of matrix

    Parameters:

    * matrix (matrix): The matrix to transpose

    Return (matrix): The transpose of the matrix
    """

    return np.transpose(matrix)


def linalg_matrix_inv(matrix):
    """
    Compute multiplicative inverse of matrix

    Parameters:

    * matrix (matrix): The matrix to invert

    Return (matrix): The inverse of the matrix
    """

    return np.linalg.inv(matrix)


def linalg_negative(a):
    """
    Negate vector or matrix

    Parameters:

    * a (array or matrix): The input to invert

    Return (array or matrix): The negated input
    """

    return np.negative(a)


def linalg_matrix_det(matrix):
    """
    Compute determinant of matrix

    Parameters:

    * matrix (matrix): The matrix

    Return (number): The determinant of the matrix
    """

    return np.linalg.det(matrix)


def linalg_matrix_conj(matrix):
    """
    Compute conjugate transpose of matrix

    Parameters:

    * matrix (matrix): The input matrix

    Return (matrix): The conjugate of the matrix
    """

    return np.conjugate(matrix).T


def linalg_matrix_eigenvalues(matrix):
    """
    Compute eigenvalues of matrix

    Parameters:

    * matrix (matrix): The input matrix

    Return (array): The eigenvalues of the matrix
    """

    return np.linalg.eigvals(matrix)


def linalg_matrix_eigenvectors(matrix):
    """
    Compute eigenvectors of matrix

    Parameters:

    * matrix (matrix): The input matrix

    Return (List[array]): The eigenvectors of the matrix
    """

    w, v = np.linalg.eig(matrix)
    return v


def linalg_min(a):
    """
    Find minimum value in vector or matrix

    Parameters:

    * a (array or matrix): The input to search

    Return (number): The minimum value
    """

    return np.min(a)


def linalg_max(a):
    """
    Find maximum value in vector or matrix

    Parameters:

    * a (array or matrix): The input to search

    Return (number): The maximum value
    """

    return np.max(a)


def linalg_argmin(a):
    """
    Find the indices of the minimum value in vector or matrix

    Parameters:

    * a (array or matrix): The input to search

    Return (number or array): The minimum value indices
    """

    a1 = np.array(a, dtype=np.float64)
    x = np.unravel_index(np.argmin(a1, axis=None), a1.shape)
    if len(x) == 1:
        return int(x[0])
    return x


def linalg_argmax(a):
    """
    Find the indices of the maximum value in vector or matrix

    Parameters:

    * a (array or matrix): The input to search

    Return (number or array): The minimum value indices
    """

    a1 = np.array(a, dtype=np.float64)
    x = np.unravel_index(np.argmax(a1, axis=None), a1.shape)
    if len(x) == 1:
        return int(x[0])
    return x


def linalg_matrix_pinv(matrix):
    """
    Compute Moore-Penrose pseudo-inverse of matrix

    Parameters:

    * matrix (matrix): The matrix to invert

    Return (matrix): The inverse of the matrix
    """

    return np.linalg.pinv(matrix)


def linalg_matrix_trace(matrix):
    """
    Compute the trace of matrix

    Parameters:

    * matrix (matrix): The matrix

    Return (number): The trace of the matrix
    """

    return np.trace(matrix)


def linalg_matrix_diag(matrix):
    """
    Compute the diagonal of matrix

    Parameters:

    * matrix (matrix): The matrix

    Return (array): The diagonal of the matrix
    """

    return np.diag(matrix)


def linalg_hat(a):
    """
    Construct skew-symmetric matrix from vector

    Parameters:

    * a (array): The 3 element vector

    Return (matrix): The skew symmetric matrix
    """

    a1 = np.array(a, dtype=np.float64)
    assert a1.shape == (3,)
    a = a1[0]
    b = a1[1]
    c = a1[2]
    return [[0, -c, b], [c, 0, -a], [-b, a, 0]]


def linalg_sum(a):
    """
    Sum all elements in vector or matrix

    Parameters:

    * a (array or matrix): The input to sum

    Return (number): The sum of all elements
    """

    return np.sum(a)


def linalg_multiply(a):
    """
    Multiple all elements in vector or matrix

    Parameters:

    * a (array or matrix): The input to multiply

    Return (number): The product of all elements
    """

    return np.prod(a)


def linalg_matrix_add(a, b):
    """
    Add two matrices

    Parameters:

    a (matrix): The first matrix
    b (matrix): The second matrix

    Return (matrix): The sum of the two matrices
    """

    return np.add(a, b)


def linalg_matrix_subtract(a, b):
    """
    Subtract two matrices

    Parameters:

    a (matrix): The first matrix
    b (matrix): The second matrix

    Return (matrix): The result of (a-b)
    """

    return np.subtract(a, b)


def linalg_matrix_multiply(a, b):
    """
    Multiply two matrices

    Parameters:

    a (matrix): The first matrix
    b (matrix): The second matrix

    Return (matrix): The matrix product of ab
    """

    return np.matmul(a, b)


def linalg_elem_add(a, b):
    """
    Add matrices/vectors a and b elementwise

    Parameters:

    a (array or matrix): The first operand
    b (array or matrix): The second operand

    Return (array or matrix): The sum of the operands

    """

    return np.add(a, b)


def linalg_elem_subtract(a, b):
    """
    Subtract matrices/vectors b from a elementwise

    Parameters:

    a (array or matrix): The first operand
    b (array or matrix): The second operand

    Return (array or matrix): The elementwise result of (a-b)

    """

    return np.subtract(a, b)


def linalg_elem_multiply(a, b):
    """
    Multiply matrices/vectors a and b elementwise

    Parameters:

    a (array or matrix): The first operand
    b (array or matrix): The second operand

    Return (array or matrix): The elementwise product of the operands

    """

    return np.multiply(a, b)


def linalg_elem_divide(a, b):
    """
    Divide matrices/vectors a by b elementwise

    Parameters:

    a (array or matrix): The first operand
    b (array or matrix): The second operand

    Return (array or matrix): The elementwise quotient of the operands

    """

    return np.divide(a, b)


def linalg_dot(a, b):
    """
    Compute dot product of a and b

    Parameters:

    a (array): The first operand
    b (array: The second operand

    Return (array): The result of a dot b

    """

    return np.dot(a, b)


def linalg_cross(a, b):
    """
    Compute cross product of a and b

    Parameters:

    a (array): The first operand
    b (array: The second operand

    Return (array): The result of a cross b

    """

    return np.cross(a, b)


def linalg_matrix_solve(A, b):
    """
    Solve Ax = b for x, given A and b

    Parameters:

    A (matrix): The matrix
    b (array): The vector

    Return (matrix): The solution for x
    """

    return np.linalg.solve(A, b)


def linalg_vector_get_elem(a, n):
    """
    Return vector element n

    Parameters:

    a (array): The vector
    n (int): The index

    Return (number): a[n]
    """

    return a[n]


def linalg_vector_len(a):
    """
    Return length of vector

    Parameters:

    a (array): The vector

    Return (number): The length of vector
    """

    return len(a)


def linalg_vector_set_elem(a, n, v):
    """
    Set vector element n to v. Returns copy of matrix
    with change.

    Parameters:

    a (array): The vector
    n (int): The index
    v (number): The new value
    """
    a1 = a.copy()
    a1[n] = v
    return a1


def linalg_matrix_get_elem(a, m, n):
    """
    Return matrix element m, n

    Parameters:

    a (array): The vector
    m (int): The row index
    n (int): The column index

    Return (number): a[m,n]
    """

    return a[m, n]


def linalg_matrix_set_elem(a, m, n, v):
    """
    Set matrix element m, n. Returns copy
    of matrix with change

    Parameters:

    a (array): The vector
    m (int): The row index
    n (int): The column index
    v (float): The new value
    """
    a1 = a.copy()
    a1[m, n] = v
    return a1


def linalg_matrix_size(a):
    """
    Return matrix size

    Parameters:

    a (array): The vector

    Return (array): [m,n] size of matrix
    """

    return a.shape


def linalg_norm(a):
    """
    Compute the length (Euclidean norm) of a vector, or the Frobenius norm of a matrix

    Parameters:

    * a (array or matrix): The input

    Return (number): The norm
    """
    return float(np.linalg.norm(a))


def linalg_normalize(a):
    """
    Scale a vector to length 1

    Parameters:

    * a (array): The vector

    Return (array): The unit vector in the direction of a
    """
    a = np.asarray(a, dtype=np.float64)
    n = np.linalg.norm(a)
    assert n > 0, "Cannot normalize a zero vector"
    return a / n


def linalg_abs(a):
    """
    Compute the absolute value of each element

    Parameters:

    * a (array or matrix): The input

    Return (array or matrix): The elementwise absolute values
    """
    return np.abs(a)


def linalg_sqrt(a):
    """
    Compute the square root of each element

    Parameters:

    * a (array or matrix): The input

    Return (array or matrix): The elementwise square roots
    """
    return np.sqrt(a)


def linalg_distance(a, b):
    """
    Compute the distance between two points, the length of (a - b)

    Parameters:

    * a (array): The first point
    * b (array): The second point

    Return (number): The distance
    """
    return float(np.linalg.norm(np.subtract(a, b)))


def linalg_angle_between(a, b):
    """
    Compute the angle between two vectors in radians, from 0 to pi

    Parameters:

    * a (array): The first vector
    * b (array): The second vector

    Return (number): The angle in radians
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    na = np.linalg.norm(a)
    nb = np.linalg.norm(b)
    assert na > 0 and nb > 0, "Cannot compute the angle of a zero vector"
    a = a / na
    b = b / nb
    # More accurate than arccos(dot) for nearly parallel vectors
    return float(2.0 * np.arctan2(np.linalg.norm(a - b), np.linalg.norm(a + b)))


def linalg_is_close(a, b, tolerance):
    """
    Test if two numbers, vectors or matrices are equal within a tolerance

    Parameters:

    * a (number, array or matrix): The first input
    * b (number, array or matrix): The second input
    * tolerance (number): The largest allowed difference between elements

    Return (bool): True if every element of a is within tolerance of the matching element of b
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    assert a.shape == b.shape or a.ndim == 0 or b.ndim == 0, f"Size mismatch: {a.shape} and {b.shape}"
    return bool(np.allclose(a, b, rtol=0.0, atol=tolerance))


def linalg_identity(n):
    """
    Create an identity matrix

    Parameters:

    * n (int): The number of rows and columns

    Return (matrix): The n x n identity matrix
    """
    return np.eye(int(n), dtype=np.float64)


def linalg_vector_slice(a, start, end):
    """
    Get part of a vector: the elements from index start up to, but not including, index end. Indexes start at 0.

    Parameters:

    * a (array): The vector
    * start (int): The index of the first element
    * end (int): The index after the last element

    Return (array): The elements a[start] to a[end-1]
    """
    return np.array(np.asarray(a)[int(start) : int(end)], dtype=np.float64)


def linalg_concatenate(a, b):
    """
    Join two vectors end to end

    Parameters:

    * a (array or number): The first vector
    * b (array or number): The second vector

    Return (array): The elements of a followed by the elements of b
    """
    a = np.atleast_1d(np.asarray(a, dtype=np.float64))
    b = np.atleast_1d(np.asarray(b, dtype=np.float64))
    assert a.ndim == 1 and b.ndim == 1, "Only vectors can be joined"
    return np.concatenate([a, b])


def linalg_matrix_get_row(a, i):
    """
    Get a row of a matrix. Indexes start at 0.

    Parameters:

    * a (matrix): The matrix
    * i (int): The row index

    Return (array): Row i of the matrix
    """
    return np.array(np.asarray(a)[int(i), :], dtype=np.float64)


def linalg_matrix_get_column(a, i):
    """
    Get a column of a matrix. Indexes start at 0.

    Parameters:

    * a (matrix): The matrix
    * i (int): The column index

    Return (array): Column i of the matrix
    """
    return np.array(np.asarray(a)[:, int(i)], dtype=np.float64)


def linalg_matrix_set_row(a, i, v):
    """
    Set a row of a matrix. Returns a copy of the matrix with the change.

    Parameters:

    * a (matrix): The matrix
    * i (int): The row index
    * v (array): The new row

    Return (matrix): The changed matrix
    """
    a1 = np.array(a, dtype=np.float64)
    a1[int(i), :] = v
    return a1


def linalg_matrix_set_column(a, i, v):
    """
    Set a column of a matrix. Returns a copy of the matrix with the change.

    Parameters:

    * a (matrix): The matrix
    * i (int): The column index
    * v (array): The new column

    Return (matrix): The changed matrix
    """
    a1 = np.array(a, dtype=np.float64)
    a1[:, int(i)] = v
    return a1


def linalg_clip(a, lower, upper):
    """
    Limit each element to the range lower to upper

    Parameters:

    * a (number, array or matrix): The input
    * lower (number or array): The lower limit
    * upper (number or array): The upper limit

    Return (number, array or matrix): The input with each element limited to the range
    """
    assert np.all(np.asarray(lower) <= np.asarray(upper)), "The lower limit must not be greater than the upper limit"
    res = np.clip(a, lower, upper)
    return float(res) if np.ndim(res) == 0 else res


def linalg_interpolate(a, b, t):
    """
    Linear interpolation between a and b: a at t = 0, b at t = 1, and halfway between at t = 0.5

    Parameters:

    * a (number, array or matrix): The start value
    * b (number, array or matrix): The end value
    * t (number): The fraction of the way from a to b

    Return (number, array or matrix): (1 - t) * a + t * b
    """
    res = (1.0 - t) * np.asarray(a, dtype=np.float64) + t * np.asarray(b, dtype=np.float64)
    return float(res) if np.ndim(res) == 0 else res


def linalg_matrix_rank(matrix):
    """
    Compute the rank of a matrix: the number of linearly independent rows or columns

    Parameters:

    * matrix (matrix): The matrix

    Return (int): The rank
    """
    return int(np.linalg.matrix_rank(matrix))


def linalg_matrix_cond(matrix):
    """
    Compute the condition number of a matrix: the ratio of its largest and smallest singular values. Large values
    mean the matrix is close to singular, for example a robot Jacobian near a singularity.

    Parameters:

    * matrix (matrix): The matrix

    Return (number): The condition number
    """
    return float(np.linalg.cond(matrix))


def linalg_matrix_inv_cond(matrix):
    """
    Compute the inverse condition number of a matrix: the ratio of its smallest and largest singular values (numpy's
    `cond` with `p=-2`), the form usually used in robotics. It is 1 for a perfectly conditioned matrix and goes to 0
    as the matrix becomes singular, for example a robot Jacobian near a singularity.

    Parameters:

    * matrix (matrix): The matrix

    Return (number): The inverse condition number, from 0 to 1
    """
    return float(np.linalg.cond(matrix, -2))


def linalg_matrix_svd(matrix):
    """
    Compute the singular value decomposition of a matrix, A = U @ diag(S) @ Vh, in the same format as numpy's
    `np.linalg.svd(A)`: a list [U, S, Vh]. Use the Lists "get item" block or `[0]`, `[1]`, `[2]` to get each part.

    For an m x n matrix, U is m x m, S has the min(m, n) singular values in descending order, and Vh is n x n. Vh is
    V transposed: the right singular vectors are its rows. For a robot Jacobian, the rows of Vh after the last
    nonzero singular value span the null space.

    Parameters:

    * matrix (matrix): The matrix

    Return (list): [U, S, Vh]
    """
    U, S, Vh = np.linalg.svd(np.asarray(matrix, dtype=np.float64))
    return [U, S, Vh]


def linalg_mean(a):
    """
    Compute the mean of a vector, or the mean of the rows of a matrix (for example the centroid of points stored
    one per row)

    Parameters:

    * a (array or matrix): The input

    Return (number or array): The mean of the vector, or the mean row of the matrix
    """
    res = np.mean(np.asarray(a, dtype=np.float64), axis=0)
    return float(res) if np.ndim(res) == 0 else res


def linalg_std(a):
    """
    Compute the standard deviation of a vector, or of each column of a matrix (for example the spread of repeated
    measurements stored one per row)

    Parameters:

    * a (array or matrix): The input

    Return (number or array): The standard deviation of the vector, or of each column of the matrix
    """
    res = np.std(np.asarray(a, dtype=np.float64), axis=0)
    return float(res) if np.ndim(res) == 0 else res


def linalg_matrix_lstsq(A, b):
    """
    Solve Ax = b for x in the least squares sense: the x that minimizes the length of (Ax - b). Use this when there
    are more equations than unknowns, for example fitting to measurements.

    Parameters:

    * A (matrix): The matrix
    * b (array): The vector

    Return (array): The least squares solution for x
    """
    return np.linalg.lstsq(A, b, rcond=None)[0]


def global_variable_get(global_name):
    """
    Get the value of a global variable from the global variable table.

    Parameters:

    * global_name (str): The name of the global variable

    Return (Any): The value of the variable.
    """

    var_storage = _var_storage()
    return _plain_value(var_storage, global_name, var_storage.getf_variable_value("globals", global_name).data)


def _var_storage():
    return PyriSandboxContext.device_manager.get_device_client("variable_storage", 1)


def _plain_value(var_storage, global_name, v):
    # A one-element array of a scalar datatype is a number
    if not isinstance(v, np.ndarray):
        return v
    var_info = var_storage.getf_variable_info("globals", global_name)
    var_type = RR.TypeDefinition()
    var_type.FromString(var_info.datatype)
    if var_type.ArrayType == RR.DataTypes_ArrayTypes_none:
        if issubclass(v.dtype.type, np.floating):
            return float(v[0])
        elif issubclass(v.dtype.type, np.integer):
            return int(v[0])
        return v[0]
    return v


def global_variable_set(global_name, value):
    """
    Set the value of a global variable in the global variable table. Global
    variable must already exist, and the specified value must be compatible
    with the global variable type.

    Parameters:

    * global_name (str): The name of the global variable
    * value (Any): The new value of the global variable
    """

    device_manager = PyriSandboxContext.device_manager
    var_storage = device_manager.get_device_client("variable_storage", 1)
    var_info = var_storage.getf_variable_info("globals", global_name)
    var_type = var_info.datatype

    var_value = RR.VarValue(value, var_type)
    var_storage.setf_variable_value("globals", global_name, var_value)


def global_variable_add(global_name, datatype, value, persistence, reset_value, tags=None):
    """
    Adds a new variable to the global variable table. The variable must not
    already exist.

    Parameters:

    * global_name (str): The name of the new global variable. Must match regex `^[a-zA-Z](?:\\w*[a-zA-Z0-9])?$`.
    * datatype (str): The type of the new variable. May be `number`, `array`, `matrix`, `string`, or
      a valid Robot Raconteur data type.
    * value (Any): The new variable value
    * persistence (str): The persistence of the new variable. May be `normal`, `temporary`,
      `persistent`, or `constant`.
    * reset_value (Any): The reset value of the variable. May be `None` for no value.
    * tags (list): Tags for the variable, such as `["kind:joint_pose", "bundle:poses=1"]`. May be `None`.
    """

    m = re.match("^[a-zA-Z](?:\\w*[a-zA-Z0-9])?$", global_name)
    assert m, f'Global name "{global_name}" is invalid'

    datatype = datatype.lower()
    if datatype == "number":
        rr_datatype = "double"
    elif datatype == "array":
        rr_datatype = "double[]"
    elif datatype == "matrix":
        rr_datatype = "double[*]"
    elif datatype == "string":
        rr_datatype = "string"
    else:
        assert False, f"Invalid type for new global variable: {datatype}"

    device_manager = PyriSandboxContext.device_manager
    node = PyriSandboxContext.node
    var_storage = device_manager.get_device_client("variable_storage", 1)

    var_consts = node.GetConstants("tech.pyri.variable_storage", var_storage)
    variable_persistence = var_consts["VariablePersistence"]

    pers = persistence.lower()
    if pers == "normal":
        rr_pers = variable_persistence["normal"]
    elif pers == "temporary":
        rr_pers = variable_persistence["temporary"]
    elif pers == "persistent":
        rr_pers = variable_persistence["persistent"]
    elif pers == "constant":
        rr_pers = variable_persistence["const"]
    else:
        assert False, f"Invalid persistence for new global variable: {pers}"

    var_storage.add_variable3(
        new_variable_definition(
            PyriSandboxContext.node,
            var_storage,
            "globals",
            global_name,
            rr_datatype,
            RR.VarValue(value, rr_datatype),
            list(tags or []),
            persistence=rr_pers,
            reset_value=RR.VarValue(reset_value if reset_value is not None else value, rr_datatype),
            doc="User created variable",
        ),
        False,
    )


def global_variable_delete(global_name):
    """
    Deletes a global variable

    Parameters:

    * global_name (str): The name of the global variable to delete
    """

    device_manager = PyriSandboxContext.device_manager
    var_storage = device_manager.get_device_client("variable_storage", 1)

    var_storage.delete_variable("globals", global_name)


def global_variable_tags(global_name):
    """
    Get the tags of a global variable, such as `["kind:joint_pose", "bundle:poses=2"]`.

    Parameters:

    * global_name (str): The name of the global variable

    Return (list): The tags
    """

    return list(_var_storage().getf_variable_tags("globals", global_name))


def global_variable_tag_add(global_name, tag):
    """
    Add a tag to a global variable. The tag's category and name must be defined (see the Globals panel's Edit Tags).

    Parameters:

    * global_name (str): The name of the global variable
    * tag (str): The tag, `category:name` or `category:name=param`
    """

    _var_storage().add_variable_tags("globals", global_name, [tag])


def global_variable_tag_remove(global_name, tag):
    """
    Remove a tag from a global variable. A tag's param is ignored: removing `bundle:poses` removes `bundle:poses=2`.

    Parameters:

    * global_name (str): The name of the global variable
    * tag (str): The tag
    """

    _var_storage().remove_variable_tags("globals", global_name, [tag])


def global_bundle_names(category="bundle"):
    """
    List the bundles of global variables, or the bundles of a bundle attribute category, such as
    `global_bundle_names("image_sequence")` for the image sequences.

    Parameters:

    * category (str): `bundle` (default) for every bundle, or a bundle attribute category

    Return (list): The bundle names, sorted
    """

    var_storage = _var_storage()
    if category == "bundle":
        return sorted(var_storage.getf_bundle_names("globals"))
    return sorted(var_storage.query_tag_values(json.dumps({"device": "globals"}), category).keys())


def global_bundle_variables(bundle):
    """
    The global variables of a bundle, sorted by their keys (the param of `bundle:<name>=<key>`).

    Parameters:

    * bundle (str): The bundle name

    Return (list): The variable names
    """

    return [m.name for m in _var_storage().getf_bundle_variables("globals", bundle)]


def global_bundle_add(bundle, global_name, key=""):
    """
    Add a global variable to a bundle.

    Parameters:

    * bundle (str): The bundle name
    * global_name (str): The name of the global variable
    * key (str): The variable's key in the bundle, such as `3` (sorted as a number), or `""` for none
    """

    _var_storage().add_to_bundle("globals", bundle, global_name, str(key) if key is not None else "")


def global_bundle_remove(bundle, global_name):
    """
    Remove a global variable from a bundle. The variable is not deleted.

    Parameters:

    * bundle (str): The bundle name
    * global_name (str): The name of the global variable
    """

    _var_storage().remove_from_bundle("globals", bundle, global_name)


def config_current():
    """
    The current configuration, such as `real` or `sim`. A per-configuration global variable has a value for each
    configuration, and `global_variable_get` returns the current configuration's.

    Return (str): The name of the current configuration
    """

    return _var_storage().getf_current_configuration()


def global_variable_get_for_config(global_name, config):
    """
    Get the value of a per-configuration global variable in a configuration that may not be the current one.

    Parameters:

    * global_name (str): The name of the global variable
    * config (str): The configuration

    Return (Any): The value of the variable in the configuration
    """

    var_storage = _var_storage()
    v = var_storage.getf_variable_value_for_configuration("globals", global_name, config).data
    return _plain_value(var_storage, global_name, v)


def _global_filter(filter):
    # A MongoDB query (a dict, or JSON text) on the global variables. Its device is always globals
    if filter is None or filter == "":
        filter = {}
    if isinstance(filter, str):
        filter = json.loads(filter)
    assert isinstance(filter, dict), "The filter must be a dict, such as {'tags': 'kind:joint_pose'}"
    return json.dumps({"$and": [{"device": "globals"}, filter]})


def global_variable_query(filter):
    """
    Find global variables with a MongoDB query on each variable's name, datatype, doc, tags and more. For example
    `global_variable_query({"tags": "kind:joint_pose"})`, or
    `global_variable_query({"tags": {"$all": ["image_sequence:seq1", "kind:image"]}})`.

    Parameters:

    * filter (dict): The query

    Return (list): The names of the matching variables, sorted
    """

    return sorted(v.name for v in _var_storage().query_variables(_global_filter(filter)))


def global_variable_query_count(filter):
    """
    Count the global variables that match a MongoDB query (see `global_variable_query`).

    Parameters:

    * filter (dict): The query

    Return (int): The number of matching variables
    """

    return int(_var_storage().query_variables_count(_global_filter(filter)))


def global_variables_with_tag(tag):
    """
    The global variables with a tag. A tag without a param matches any param: `bundle:poses` matches
    `bundle:poses=2`.

    Parameters:

    * tag (str): The tag, such as `kind:joint_pose`

    Return (list): The names of the variables, sorted
    """

    return sorted(_var_storage().filter_variables("globals", "", [tag]))


def _convert_to_pose(a):
    # TODO: Convert named pose, transform, etc to pose
    if hasattr(a, "pose"):
        if hasattr(a.pose, "pose"):
            return a.pose.pose
        return a.pose
    return a


def geometry_pose_new(x, y, z, r_r, r_p, r_y):
    """
    Create a new pose using XYZ-RPY format. Units are meters and radians (use
    `geometry_degrees_to_radians()` to convert from degrees)

    Parameters:

    * x (float): X position in meters
    * y (float): Y position in meters
    * z (float): Z position in meters
    * r_r (float): Roll in radians
    * r_p (float): Pitch in radians
    * r_y (float): Yaw in radians

    Return (Pose): Pose named array
    """

    xyz = np.array([x, y, z], dtype=np.float64)
    rpy = np.array([r_r, r_p, r_y], dtype=np.float64)

    geom_util = GeometryUtil(node=PyriSandboxContext.node)

    return geom_util.xyz_rpy_to_pose(xyz, rpy)


def geometry_pose_component_get(pose, component_name):
    """
    Get an XYZ-RPY component of a pose, in meters or radians.

    Parameters:

    * pose (Pose): The pose
    * component_name (str): The component to get. May be `X`, `Y`, `Z`, `R_R`, `R_P`, or `R_Y`

    Return (float): The pose value, in meters or radians
    """

    geom_util = GeometryUtil(node=PyriSandboxContext.node)
    xyz, rpy = geom_util.pose_to_xyz_rpy(_convert_to_pose(pose))

    if component_name == "X":
        return float(xyz[0])
    if component_name == "Y":
        return float(xyz[1])
    if component_name == "Z":
        return float(xyz[2])
    if component_name == "R_R":
        return float(rpy[0])
    if component_name == "R_P":
        return float(rpy[1])
    if component_name == "R_Y":
        return float(rpy[2])
    assert False, "Invalid pose component"


def geometry_pose_component_set(pose, component_name, value):
    """
    Set an XYZ-RPY component of a pose. This function does not modify in place.
    It returns a new pose.

    Parameters:

    * pose (Pose): The pose
    * component_name (str): The component to get. May be `X`, `Y`, `Z`, `R_R`, `R_P`, or `R_Y`
    * value (float): The new pose component value in meters or radians

    Return (Pose): The new pose with updated value

    """
    geom_util = GeometryUtil(node=PyriSandboxContext.node)
    xyz, rpy = geom_util.pose_to_xyz_rpy(_convert_to_pose(pose))
    # Copies that can be changed (pose_to_xyz_rpy may return tuples)
    xyz = np.array(xyz, dtype=np.float64)
    rpy = np.array(rpy, dtype=np.float64)

    if component_name == "X":
        xyz[0] = value
    elif component_name == "Y":
        xyz[1] = value
    elif component_name == "Z":
        xyz[2] = value
    elif component_name == "R_R":
        rpy[0] = value
    elif component_name == "R_P":
        rpy[1] = value
    elif component_name == "R_Y":
        rpy[2] = value
    else:
        assert False, "Invalid pose component"

    return geom_util.xyz_rpy_to_pose(xyz, rpy)


def geometry_pose_multiply(pose_a, pose_b):
    """
    Multiply one pose with another

    Parameters:

    * pose_a (Pose): The first pose
    * pose_b (Pose): The second pose

    Return (Pose): The result of the multiplication
    """

    geom_util = GeometryUtil(node=PyriSandboxContext.node)
    T_a = geom_util.pose_to_rox_transform(_convert_to_pose(pose_a))
    T_b = geom_util.pose_to_rox_transform(_convert_to_pose(pose_b))
    T_res = T_a * T_b
    return geom_util.rox_transform_to_pose(T_res)


def geometry_pose_inv(pose):
    """
    Invert a pose

    Parameters:

    pose (Pose): The pose to invert

    Return (Pose): The inverted pose
    """
    geom_util = GeometryUtil(node=PyriSandboxContext.node)
    T_rox = geom_util.pose_to_rox_transform(_convert_to_pose(pose))
    T_res = T_rox.inv()
    return geom_util.rox_transform_to_pose(T_res)


def geometry_pose_to_transform(pose):
    """
    Convert a pose to a rox.Transform, for use with the rox functions (rox.fwdkin, rox.slerp, ...)

    Parameters:

    pose (Pose): The pose

    Return (rox.Transform): The transform, with rotation matrix R and position vector p
    """
    geom_util = GeometryUtil(node=PyriSandboxContext.node)
    return geom_util.pose_to_rox_transform(_convert_to_pose(pose))


def geometry_transform_to_pose(transform):
    """
    Convert a rox.Transform to a pose

    Parameters:

    transform (rox.Transform): The transform

    Return (Pose): The pose
    """
    assert type(transform) is rox.Transform, "Expected a rox.Transform"
    geom_util = GeometryUtil(node=PyriSandboxContext.node)
    return geom_util.rox_transform_to_pose(transform)


def _to_transform(pose):
    return GeometryUtil(node=PyriSandboxContext.node).pose_to_rox_transform(_convert_to_pose(pose))


def _from_transform(T):
    return GeometryUtil(node=PyriSandboxContext.node).rox_transform_to_pose(T)


def _rotation_matrix_arg(R):
    R = np.asarray(R, dtype=np.float64)
    assert R.shape == (3, 3), "Expected a 3 x 3 rotation matrix"
    assert np.allclose(R.T @ R, np.eye(3), atol=1e-6) and np.linalg.det(R) > 0, "Not a valid rotation matrix"
    return R


def _vector3_arg(v, what):
    v = np.asarray(v, dtype=np.float64).flatten()
    assert v.shape == (3,), f"Expected a 3 element {what}"
    return v


def geometry_rotation_matrix(axis, angle):
    """
    Create a rotation matrix for a rotation about an axis

    Parameters:

    * axis (array): The 3 element rotation axis. It does not need to be a unit vector.
    * angle (float): The rotation angle in radians

    Return (matrix): The 3 x 3 rotation matrix
    """
    k = _vector3_arg(axis, "axis")
    n = np.linalg.norm(k)
    assert n > 0, "The rotation axis must not be zero"
    return rox.rot(k / n, float(angle))


def geometry_rotation_to_rpy(R):
    """
    Convert a rotation matrix to roll, pitch and yaw angles in radians, the same convention that poses use

    Parameters:

    * R (matrix): The 3 x 3 rotation matrix

    Return (array): [roll, pitch, yaw] in radians
    """
    return np.array(rox.R2rpy(_rotation_matrix_arg(R)), dtype=np.float64)


def geometry_rpy_to_rotation(rpy):
    """
    Convert roll, pitch and yaw angles in radians to a rotation matrix

    Parameters:

    * rpy (array): [roll, pitch, yaw] in radians

    Return (matrix): The 3 x 3 rotation matrix
    """
    return rox.rpy2R(_vector3_arg(rpy, "roll, pitch, yaw vector"))


def geometry_rotation_to_quaternion(R):
    """
    Convert a rotation matrix to a unit quaternion [w, x, y, z]

    Parameters:

    * R (matrix): The 3 x 3 rotation matrix

    Return (array): The quaternion [w, x, y, z]
    """
    return np.asarray(rox.R2q(_rotation_matrix_arg(R)), dtype=np.float64)


def geometry_quaternion_to_rotation(q):
    """
    Convert a quaternion [w, x, y, z] to a rotation matrix. The quaternion is normalized first.

    Parameters:

    * q (array): The quaternion [w, x, y, z]

    Return (matrix): The 3 x 3 rotation matrix
    """
    q = np.asarray(q, dtype=np.float64).flatten()
    assert q.shape == (4,), "Expected a 4 element quaternion [w, x, y, z]"
    n = np.linalg.norm(q)
    assert n > 0, "The quaternion must not be zero"
    return rox.q2R(q / n)


def geometry_rotation_to_rotation_vector(R):
    """
    Convert a rotation matrix to a rotation vector: the rotation axis scaled by the rotation angle in radians

    Parameters:

    * R (matrix): The 3 x 3 rotation matrix

    Return (array): The 3 element rotation vector
    """
    k, theta = rox.R2rot(_rotation_matrix_arg(R))
    return np.asarray(k, dtype=np.float64) * theta


def geometry_rotation_vector_to_rotation(v):
    """
    Convert a rotation vector (the rotation axis scaled by the rotation angle in radians) to a rotation matrix

    Parameters:

    * v (array): The 3 element rotation vector

    Return (matrix): The 3 x 3 rotation matrix
    """
    v = _vector3_arg(v, "rotation vector")
    theta = np.linalg.norm(v)
    if theta < 1e-15:
        return np.eye(3)
    return rox.rot(v / theta, theta)


def geometry_pose_get_rotation(pose):
    """
    Get the orientation of a pose as a rotation matrix

    Parameters:

    * pose (Pose): The pose

    Return (matrix): The 3 x 3 rotation matrix
    """
    return _to_transform(pose).R


def geometry_pose_get_position(pose):
    """
    Get the position of a pose as a vector, in meters

    Parameters:

    * pose (Pose): The pose

    Return (array): The position [x, y, z] in meters
    """
    return _to_transform(pose).p


def geometry_pose_from_rotation_position(R, p):
    """
    Create a pose from a rotation matrix and a position

    Parameters:

    * R (matrix): The 3 x 3 rotation matrix
    * p (array): The position [x, y, z] in meters

    Return (Pose): The pose
    """
    return _from_transform(rox.Transform(_rotation_matrix_arg(R), _vector3_arg(p, "position")))


def geometry_pose_to_matrix(pose):
    """
    Convert a pose to a 4 x 4 homogeneous transform matrix

    Parameters:

    * pose (Pose): The pose

    Return (matrix): The 4 x 4 matrix [[R, p], [0, 0, 0, 1]], position in meters
    """
    T = _to_transform(pose)
    H = np.eye(4)
    H[0:3, 0:3] = T.R
    H[0:3, 3] = T.p
    return H


def geometry_matrix_to_pose(H):
    """
    Convert a 4 x 4 homogeneous transform matrix to a pose

    Parameters:

    * H (matrix): The 4 x 4 matrix [[R, p], [0, 0, 0, 1]], position in meters

    Return (Pose): The pose
    """
    H = np.asarray(H, dtype=np.float64)
    assert H.shape == (4, 4), "Expected a 4 x 4 matrix"
    assert np.allclose(H[3, :], [0, 0, 0, 1]), "The last row of a homogeneous transform must be [0, 0, 0, 1]"
    return geometry_pose_from_rotation_position(H[0:3, 0:3], H[0:3, 3])


def geometry_pose_transform_point(pose, point):
    """
    Transform a point by a pose: rotate it by the pose orientation, then add the pose position. Use this to
    convert a point in a frame, such as a tool or a camera, to the frame the pose is relative to.

    Parameters:

    * pose (Pose): The pose
    * point (array): The point [x, y, z] in meters

    Return (array): The transformed point [x, y, z] in meters
    """
    T = _to_transform(pose)
    return T.R @ _vector3_arg(point, "point") + T.p


def geometry_pose_distance(pose_a, pose_b):
    """
    Compute the distance between the positions of two poses, in meters

    Parameters:

    * pose_a (Pose): The first pose
    * pose_b (Pose): The second pose

    Return (float): The distance in meters
    """
    return float(np.linalg.norm(_to_transform(pose_a).p - _to_transform(pose_b).p))


def geometry_pose_rotation_angle(pose_a, pose_b):
    """
    Compute the angle of the rotation from the orientation of one pose to the orientation of another, in radians
    from 0 to pi

    Parameters:

    * pose_a (Pose): The first pose
    * pose_b (Pose): The second pose

    Return (float): The angle in radians
    """
    R = _to_transform(pose_a).R.T @ _to_transform(pose_b).R
    _, theta = rox.R2rot(R)
    return float(abs(theta))


def geometry_pose_interpolate(pose_a, pose_b, t):
    """
    Interpolate between two poses: pose_a at t = 0, pose_b at t = 1. The position is interpolated in a straight line,
    and the orientation rotates at a constant rate about a fixed axis (spherical linear interpolation).

    Parameters:

    * pose_a (Pose): The start pose
    * pose_b (Pose): The end pose
    * t (float): The fraction of the way from pose_a to pose_b, from 0 to 1

    Return (Pose): The interpolated pose
    """
    t = float(t)
    assert 0.0 <= t <= 1.0, "The fraction must be from 0 to 1"
    T_a = _to_transform(pose_a)
    T_b = _to_transform(pose_b)
    k, theta = rox.R2rot(T_a.R.T @ T_b.R)
    R = T_a.R @ rox.rot(np.asarray(k, dtype=np.float64), t * theta)
    p = (1.0 - t) * T_a.p + t * T_b.p
    return _from_transform(rox.Transform(R, p))


def _points_arg(points, what):
    points = np.asarray(points, dtype=np.float64)
    assert points.ndim == 2 and points.shape[1] == 3, f"{what} must be a matrix with one [x, y, z] point per row"
    return points


def geometry_fit_transform(points_a, points_b):
    """
    Find the pose that best maps one set of points onto another (least squares rigid transform, the Kabsch
    algorithm). Use this for calibration: points_a are points measured in one frame, such as a fixture or camera
    frame, and points_b are the same points measured in another frame, such as the robot base frame. Then
    geometry_pose_transform_point(pose, a) is approximately b for each pair.

    Parameters:

    * points_a (matrix): N x 3 matrix, one [x, y, z] point per row, at least 3 points not in a line
    * points_b (matrix): N x 3 matrix, the matching points in the same order

    Return (Pose): The pose that maps points_a onto points_b
    """
    a = _points_arg(points_a, "points_a")
    b = _points_arg(points_b, "points_b")
    assert a.shape == b.shape, "points_a and points_b must have the same number of points"
    assert a.shape[0] >= 3, "At least 3 points are required"
    ca = a.mean(axis=0)
    cb = b.mean(axis=0)
    H = (a - ca).T @ (b - cb)
    U, S, Vt = np.linalg.svd(H)
    assert S[1] > 1e-9 * max(S[0], 1e-300), "The points must not all be in a line"
    D = np.diag([1.0, 1.0, np.sign(np.linalg.det(Vt.T @ U.T))])
    R = Vt.T @ D @ U.T
    p = cb - R @ ca
    return _from_transform(rox.Transform(R, p))


def geometry_fit_plane(points):
    """
    Find the plane that best fits a set of points (least squares). The plane is returned as [nx, ny, nz, d]: the
    unit normal n and offset d, so that dot(n, x) = d for points x on the plane. The normal points away from the
    origin when d is not zero.

    Parameters:

    * points (matrix): N x 3 matrix, one [x, y, z] point per row, at least 3 points not in a line

    Return (array): [nx, ny, nz, d]
    """
    pts = _points_arg(points, "points")
    assert pts.shape[0] >= 3, "At least 3 points are required"
    c = pts.mean(axis=0)
    _, S, Vt = np.linalg.svd(pts - c)
    assert S[1] > 1e-9 * max(S[0], 1e-300), "The points must not all be in a line"
    n = Vt[2]
    d = float(n @ c)
    if d < 0:
        n = -n
        d = -d
    return np.array([n[0], n[1], n[2], d])


def _convert_angles(value, convert):
    a = convert(np.asarray(value, dtype=np.float64))
    return float(a) if a.ndim == 0 else a.tolist()


def geometry_degrees_to_radians(value):
    """
    Convert an angle, or a list of angles such as a joint position, from degrees to radians. Joint positions
    and pose orientations (RPY) are in radians.

    Parameters:

    * value (float or array): The angle or angles in degrees

    Return (float or array): The angle or angles in radians
    """
    return _convert_angles(value, np.deg2rad)


def geometry_radians_to_degrees(value):
    """
    Convert an angle, or a list of angles such as a joint position, from radians to degrees. Joint positions
    and pose orientations (RPY) are in radians.

    Parameters:

    * value (float or array): The angle or angles in radians

    Return (float or array): The angle or angles in degrees
    """
    return _convert_angles(value, np.rad2deg)


_LENGTH_UNIT_SCALES = {"meters": 1.0, "millimeters": 0.001}
_ANGLE_UNIT_SCALES = {"radians": 1.0, "degrees": np.pi / 180.0}


def _unit_scale(units, scales, what):
    assert isinstance(units, str) and units.lower() in scales, (
        f"Invalid {what} units {units!r}: must be one of {', '.join(repr(u) for u in scales)}"
    )
    return scales[units.lower()]


def geometry_joint_pose_new(joint_position: str, units: str):
    """
    Create a new joint pose (joint position) from angles in radians or degrees. The result is in radians, the
    units robot joint positions use.

    Parameters:

    * joint_position (str or array): The joint angles, as a list or as text separated by commas such as
      `"0, 90, -45, 0, 30, 0"`
    * units (str): The units of the angles: `degrees` or `radians`

    Return (array): The joint position in radians
    """
    scale = _unit_scale(units, _ANGLE_UNIT_SCALES, "angle")
    if isinstance(joint_position, str):
        text = joint_position.strip().strip("[]")
        try:
            values = [float(v) for v in text.split(",") if v.strip()]
        except ValueError:
            assert False, f"Invalid joint position {joint_position!r}: must be numbers separated by commas"
    else:
        values = joint_position
    a = np.asarray(values, dtype=np.float64).reshape(-1)
    return (a * scale).tolist()


def geometry_pose_new_with_units(x, y, z, r_r, r_p, r_y, translation_units: str, rotation_units: str):
    """
    Create a new pose using XYZ-RPY format, with translation in meters or millimeters and roll, pitch and yaw in
    degrees or radians. The pose is stored in meters and radians.

    Parameters:

    * x (float): X position
    * y (float): Y position
    * z (float): Z position
    * r_r (float): Roll
    * r_p (float): Pitch
    * r_y (float): Yaw
    * translation_units (str): The units of x, y and z: `meters` or `millimeters`
    * rotation_units (str): The units of roll, pitch and yaw: `degrees` or `radians`

    Return (Pose): Pose named array
    """
    t = _unit_scale(translation_units, _LENGTH_UNIT_SCALES, "translation")
    r = _unit_scale(rotation_units, _ANGLE_UNIT_SCALES, "rotation")
    return geometry_pose_new(x * t, y * t, z * t, r_r * r, r_p * r, r_y * r)


def geometry_joint_pose_get(joint_position, units: str):
    """
    Get the angles of a joint pose (joint position) in degrees or radians. Joint poses are stored in radians.

    Parameters:

    * joint_position (array): The joint position in radians, such as a joint pose global or the robot's
      joint position
    * units (str): The units to return the angles in: `degrees` or `radians`

    Return (array): The joint angles in the selected units
    """
    scale = _unit_scale(units, _ANGLE_UNIT_SCALES, "angle")
    a = np.asarray(joint_position, dtype=np.float64).reshape(-1)
    return (a / scale).tolist()


def geometry_pose_component_get_with_units(pose, component_name: str, translation_units: str, rotation_units: str):
    """
    Get an XYZ-RPY component of a pose, with x, y and z in meters or millimeters and roll, pitch and yaw in
    degrees or radians. The units that do not apply to the component are not used.

    Parameters:

    * pose (Pose): The pose
    * component_name (str): The component to get. May be `X`, `Y`, `Z`, `R_R`, `R_P`, or `R_Y`
    * translation_units (str): The units of x, y and z: `meters` or `millimeters`
    * rotation_units (str): The units of roll, pitch and yaw: `degrees` or `radians`

    Return (float): The pose value in the selected units
    """
    t = _unit_scale(translation_units, _LENGTH_UNIT_SCALES, "translation")
    r = _unit_scale(rotation_units, _ANGLE_UNIT_SCALES, "rotation")
    value = geometry_pose_component_get(pose, component_name)
    return value / (r if component_name.startswith("R_") else t)


def proc_result_get():
    """
    Return the current procedure result. This result is used
    by the main program state machine to determine the next step.

    Return (str): The current result. Default is `DEFAULT`
    """

    return PyriSandboxContext.proc_result


def proc_result_set(result):
    """
    Set the current procedure result. This result is used
    by the main program state machine to determine the next step.

    Parameters:

    * result (str): The new procedure result
    """

    PyriSandboxContext.proc_result = result


def proc_last_result_get():
    """
    Return the result code of the last procedure this procedure called, like a process return code.
    A called procedure's result is "SUCCESS" unless it set another one with proc_result_set.

    Return (str): The result code, or None if this procedure hasn't called a procedure yet
    """

    return PyriSandboxContext.proc_last_result


def _get_sandbox_functions():
    return {
        "util_copy": util_copy,
        "time_wait": time_wait,
        "time_wait_for_completion": time_wait_for_completion,
        "time_wait_for_completion_all": time_wait_for_completion_all,
        "linalg_vector": linalg_vector,
        "linalg_matrix": linalg_matrix,
        "linalg_fill_vector": linalg_fill_vector,
        "linalg_fill_matrix": linalg_fill_matrix,
        "linalg_matrix_transpose": linalg_matrix_transpose,
        "linalg_matrix_inv": linalg_matrix_inv,
        "linalg_negative": linalg_negative,
        "linalg_matrix_det": linalg_matrix_det,
        "linalg_matrix_conj": linalg_matrix_conj,
        "linalg_matrix_eigenvalues": linalg_matrix_eigenvalues,
        "linalg_matrix_eigenvectors": linalg_matrix_eigenvectors,
        "linalg_min": linalg_min,
        "linalg_max": linalg_max,
        "linalg_argmin": linalg_argmin,
        "linalg_argmax": linalg_argmax,
        "linalg_matrix_pinv": linalg_matrix_pinv,
        "linalg_matrix_trace": linalg_matrix_trace,
        "linalg_matrix_diag": linalg_matrix_diag,
        "linalg_hat": linalg_hat,
        "linalg_sum": linalg_sum,
        "linalg_multiply": linalg_multiply,
        "linalg_matrix_add": linalg_matrix_add,
        "linalg_matrix_subtract": linalg_matrix_subtract,
        "linalg_matrix_multiply": linalg_matrix_multiply,
        "linalg_elem_add": linalg_elem_add,
        "linalg_elem_subtract": linalg_elem_subtract,
        "linalg_elem_multiply": linalg_elem_multiply,
        "linalg_elem_divide": linalg_elem_divide,
        "linalg_dot": linalg_dot,
        "linalg_cross": linalg_cross,
        "linalg_matrix_solve": linalg_matrix_solve,
        "linalg_vector_get_elem": linalg_vector_get_elem,
        "linalg_vector_set_elem": linalg_vector_set_elem,
        "linalg_vector_len": linalg_vector_len,
        "linalg_matrix_get_elem": linalg_matrix_get_elem,
        "linalg_matrix_set_elem": linalg_matrix_set_elem,
        "linalg_matrix_size": linalg_matrix_size,
        "linalg_norm": linalg_norm,
        "linalg_normalize": linalg_normalize,
        "linalg_abs": linalg_abs,
        "linalg_sqrt": linalg_sqrt,
        "linalg_distance": linalg_distance,
        "linalg_angle_between": linalg_angle_between,
        "linalg_is_close": linalg_is_close,
        "linalg_identity": linalg_identity,
        "linalg_vector_slice": linalg_vector_slice,
        "linalg_concatenate": linalg_concatenate,
        "linalg_matrix_get_row": linalg_matrix_get_row,
        "linalg_matrix_get_column": linalg_matrix_get_column,
        "linalg_matrix_set_row": linalg_matrix_set_row,
        "linalg_matrix_set_column": linalg_matrix_set_column,
        "linalg_clip": linalg_clip,
        "linalg_interpolate": linalg_interpolate,
        "linalg_matrix_rank": linalg_matrix_rank,
        "linalg_matrix_cond": linalg_matrix_cond,
        "linalg_matrix_inv_cond": linalg_matrix_inv_cond,
        "linalg_matrix_svd": linalg_matrix_svd,
        "linalg_mean": linalg_mean,
        "linalg_std": linalg_std,
        "linalg_matrix_lstsq": linalg_matrix_lstsq,
        "global_variable_get": global_variable_get,
        "global_variable_set": global_variable_set,
        "global_variable_add": global_variable_add,
        "global_variable_delete": global_variable_delete,
        "global_variable_tags": global_variable_tags,
        "global_variable_tag_add": global_variable_tag_add,
        "global_variable_tag_remove": global_variable_tag_remove,
        "global_bundle_names": global_bundle_names,
        "global_bundle_variables": global_bundle_variables,
        "global_bundle_add": global_bundle_add,
        "global_bundle_remove": global_bundle_remove,
        "config_current": config_current,
        "global_variable_get_for_config": global_variable_get_for_config,
        "global_variable_query": global_variable_query,
        "global_variable_query_count": global_variable_query_count,
        "global_variables_with_tag": global_variables_with_tag,
        "geometry_pose_new": geometry_pose_new,
        "geometry_pose_new_with_units": geometry_pose_new_with_units,
        "geometry_joint_pose_new": geometry_joint_pose_new,
        "geometry_joint_pose_get": geometry_joint_pose_get,
        "geometry_pose_component_get_with_units": geometry_pose_component_get_with_units,
        "geometry_pose_component_get": geometry_pose_component_get,
        "geometry_pose_component_set": geometry_pose_component_set,
        "geometry_pose_multiply": geometry_pose_multiply,
        "geometry_pose_inv": geometry_pose_inv,
        "geometry_pose_to_transform": geometry_pose_to_transform,
        "geometry_transform_to_pose": geometry_transform_to_pose,
        "geometry_rotation_matrix": geometry_rotation_matrix,
        "geometry_rotation_to_rpy": geometry_rotation_to_rpy,
        "geometry_rpy_to_rotation": geometry_rpy_to_rotation,
        "geometry_rotation_to_quaternion": geometry_rotation_to_quaternion,
        "geometry_quaternion_to_rotation": geometry_quaternion_to_rotation,
        "geometry_rotation_to_rotation_vector": geometry_rotation_to_rotation_vector,
        "geometry_rotation_vector_to_rotation": geometry_rotation_vector_to_rotation,
        "geometry_pose_get_rotation": geometry_pose_get_rotation,
        "geometry_pose_get_position": geometry_pose_get_position,
        "geometry_pose_from_rotation_position": geometry_pose_from_rotation_position,
        "geometry_pose_to_matrix": geometry_pose_to_matrix,
        "geometry_matrix_to_pose": geometry_matrix_to_pose,
        "geometry_pose_transform_point": geometry_pose_transform_point,
        "geometry_pose_distance": geometry_pose_distance,
        "geometry_pose_rotation_angle": geometry_pose_rotation_angle,
        "geometry_pose_interpolate": geometry_pose_interpolate,
        "geometry_fit_transform": geometry_fit_transform,
        "geometry_fit_plane": geometry_fit_plane,
        "geometry_degrees_to_radians": geometry_degrees_to_radians,
        "geometry_radians_to_degrees": geometry_radians_to_degrees,
        "proc_result_get": proc_result_get,
        "proc_result_set": proc_result_set,
        "proc_last_result_get": proc_last_result_get,
    }


class PyriCommonSandboxFunctionsPluginFactory(PyriSandboxFunctionsPluginFactory):
    def get_plugin_name(self):
        return "pyri-common"

    def get_sandbox_function_names(self):
        return list(_get_sandbox_functions().keys())

    def get_sandbox_functions(self):
        return _get_sandbox_functions()


def get_sandbox_functions_factory():
    return PyriCommonSandboxFunctionsPluginFactory()
