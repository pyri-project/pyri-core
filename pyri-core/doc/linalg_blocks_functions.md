# Linear Algebra Blocks and Sandbox Functions

"Linalg" section in the Blockly toolbox. Provides blocks and functions for linear algebra operations. These functions and blocks are provided by the `pyri-common` package.

The teach pendant uses "array"/"vector" and "matrix" as shorthand for what are implemented as NumPy single and two dimensional double precision arrays. In most cases, these parameters will also accept numeric lists.

## linalg_vector

![](figures/blocks/linalg_vector.png)

    linalg_vector(string_vector)

Create a new vector from a formatted string.

Parameters:

* string_vector (str): Vector in string format

Return (array): The parsed array

## linalg_matrix

![](figures/blocks/linalg_matrix.png)

    linalg_matrix(string_matrix)

Create a new matrix from formatted string

Parameters:

* string_matrix (str): Matrix in string format

Return (matrix): The parsed matrix

## linalg_fill_vector

![](figures/blocks/linalg_fill_vector.png)

    linalg_fill_vector(length, value)

Create a new vector filled with specified value

Parameters:

* length (int): Length of new vector
* value (number): The value to fill array

Return (array): The filled vector

## linalg_fill_matrix

![](figures/blocks/linalg_fill_matrix.png)

    linalg_fill_matrix(m, n, value)

Create a new matrix filled with specified value

Parameters:

* m (int): Number of rows of new matrix
* n (int): Number of columns of new matrix
* value (number): The value to fill matrix

Return (matrix): The filled matrix

## linalg_vector_get_elem

![](figures/blocks/linalg_vector_get.png)

    linalg_vector_get_elem(a, n)

Return vector element n

Parameters:

a (array): The vector
n (int): The index

Return (number): a[n]

## linalg_vector_set_elem

![](figures/blocks/linalg_vector_set.png)

    linalg_vector_set_elem(a, n, v)

Set vector element n to v. Returns copy of matrix
with change.

Parameters:

a (array): The vector
n (int): The index
v (number): The new value

## linalg_vector_len

![](figures/blocks/linalg_vector_length.png)

    linalg_vector_len(a)

Return length of vector

Parameters:

a (array): The vector

Return (number): The length of vector

## linalg_matrix_get_elem

![](figures/blocks/linalg_matrix_get.png)

    linalg_matrix_get_elem(a, m, n)

Return matrix element m, n

Parameters:

a (array): The vector
m (int): The row index
n (int): The column index

Return (number): a[m,n]

## linalg_matrix_set_elem

![](figures/blocks/linalg_matrix_set.png)

    linalg_matrix_set_elem(a, m, n, v)

Set matrix element m, n. Returns copy
of matrix with change

Parameters:

a (array): The vector
m (int): The row index
n (int): The column index
v (float): The new value

## linalg_matrix_size

![](figures/blocks/linalg_matrix_size.png)

    linalg_matrix_size(a)

Return matrix size

Parameters:

a (array): The vector

Return (array): [m,n] size of matrix


## Unary Operations

![](figures/blocks/linalg_unary_op.png)

The Unary Operations block supports many unary operations, selected using the drop down list. The selected operation expands to one of the sandbox functions below:

### linalg_matrix_transpose

    linalg_matrix_transpose(matrix)

Compute transpose of matrix

Parameters:

* matrix (matrix): The matrix to transpose

Return (matrix): The transpose of the matrix

### linalg_matrix_inv

    linalg_matrix_inv(matrix)

Compute multiplicative inverse of matrix

Parameters:

* matrix (matrix): The matrix to invert

Return (matrix): The inverse of the matrix

### linalg_negative

    linalg_negative(a)

Negate vector or matrix

Parameters:

* a (array or matrix): The input to invert

Return (array or matrix): The negated input

### linalg_matrix_det

    linalg_matrix_det(matrix)

Compute determinant of matrix

Parameters:

* matrix (matrix): The matrix

Return (number): The determinant of the matrix

### linalg_matrix_conj

    linalg_matrix_conj(matrix)

Compute conjugate transpose of matrix

Parameters:

* matrix (matrix): The input matrix

Return (matrix): The conjugate of the matrix

### linalg_matrix_eigenvalues

    linalg_matrix_eigenvalues(matrix)

Compute eigenvalues of matrix

Parameters:

* matrix (matrix): The input matrix

Return (array): The eigenvalues of the matrix

### linalg_matrix_eigenvectors

    linalg_matrix_eigenvectors(matrix)

Compute eigenvectors of matrix

Parameters:

* matrix (matrix): The input matrix

Return (List[array]): The eigenvectors of the matrix

### linalg_min

    linalg_min(a)

Find minimum value in vector or matrix

Parameters:

* a (array or matrix): The input to search

Return (number): The minimum value

### linalg_max

    linalg_max(a)

Find maximum value in vector or matrix

Parameters:

* a (array or matrix): The input to search

Return (number): The maximum value

### linalg_argmax

    linalg_argmax(a)

Find the indices of the maximum value in vector or matrix

Parameters:

* a (array or matrix): The input to search

Return (number or array): The minimum value indices

### linalg_argmin

    linalg_argmin(a)

Find the indices of the minimum value in vector or matrix

Parameters:

* a (array or matrix): The input to search

Return (number or array): The minimum value indices

### linalg_matrix_pinv

    linalg_matrix_pinv(matrix)

Compute Moore-Penrose pseudo-inverse of matrix

Parameters:

* matrix (matrix): The matrix to invert

Return (matrix): The inverse of the matrix

### linalg_matrix_trace

    linalg_matrix_trace(matrix)

Compute the trace of matrix

Parameters:

* matrix (matrix): The matrix

Return (number): The trace of the matrix

### linalg_matrix_diag

    linalg_matrix_diag(matrix)

Compute the diagonal of matrix

Parameters:

* matrix (matrix): The matrix

Return (array): The diagonal of the matrix

### linalg_hat

    linalg_hat(a)

Construct skew-symmetric matrix from vector

Parameters:

* a (array): The 3 element vector

Return (matrix): The skew symmetric matrix

### linalg_sum

    linalg_sum(a)

Sum all elements in vector or matrix

Parameters:

* a (array or matrix): The input to sum

Return (number): The sum of all elements

### linalg_multiply

    linalg_multiply(a)

Multiple all elements in vector or matrix

Parameters:

* a (array or matrix): The input to multiply

Return (number): The product of all elements

### linalg_norm

    linalg_norm(a)

Compute the length (Euclidean norm) of a vector, or the Frobenius norm of a matrix

Parameters:

* a (array or matrix): The input

Return (number): The norm

### linalg_normalize

    linalg_normalize(a)

Scale a vector to length 1

Parameters:

* a (array): The vector

Return (array): The unit vector in the direction of a

### linalg_abs

    linalg_abs(a)

Compute the absolute value of each element

Parameters:

* a (array or matrix): The input

Return (array or matrix): The elementwise absolute values

### linalg_sqrt

    linalg_sqrt(a)

Compute the square root of each element

Parameters:

* a (array or matrix): The input

Return (array or matrix): The elementwise square roots

### linalg_matrix_rank

    linalg_matrix_rank(matrix)

Compute the rank of a matrix: the number of linearly independent rows or columns

Parameters:

* matrix (matrix): The matrix

Return (int): The rank

### linalg_matrix_cond

    linalg_matrix_cond(matrix)

Compute the condition number of a matrix: the ratio of its largest and smallest singular values. Large values
mean the matrix is close to singular, for example a robot Jacobian near a singularity.

Parameters:

* matrix (matrix): The matrix

Return (number): The condition number

### linalg_matrix_inv_cond

    linalg_matrix_inv_cond(matrix)

Compute the inverse condition number of a matrix: the ratio of its smallest and largest singular values (numpy's
`cond` with `p=-2`), the form usually used in robotics. It is 1 for a perfectly conditioned matrix and goes to 0
as the matrix becomes singular, for example a robot Jacobian near a singularity.

Parameters:

* matrix (matrix): The matrix

Return (number): The inverse condition number, from 0 to 1

### linalg_matrix_svd

    linalg_matrix_svd(matrix)

Compute the singular value decomposition of a matrix, A = U @ diag(S) @ Vh, in the same format as numpy's
`np.linalg.svd(A)`: a list [U, S, Vh]. Use the Lists "get item" block or `[0]`, `[1]`, `[2]` to get each part.

For an m x n matrix, U is m x m, S has the min(m, n) singular values in descending order, and Vh is n x n. Vh is
V transposed: the right singular vectors are its rows. For a robot Jacobian, the rows of Vh after the last
nonzero singular value span the null space.

Parameters:

* matrix (matrix): The matrix

Return (list): [U, S, Vh]

### linalg_mean

    linalg_mean(a)

Compute the mean of a vector, or the mean of the rows of a matrix (for example the centroid of points stored
one per row)

Parameters:

* a (array or matrix): The input

Return (number or array): The mean of the vector, or the mean row of the matrix

### linalg_std

    linalg_std(a)

Compute the standard deviation of a vector, or of each column of a matrix (for example the spread of repeated
measurements stored one per row)

Parameters:

* a (array or matrix): The input

Return (number or array): The standard deviation of the vector, or of each column of the matrix

## Matrix Binary Operations

![](figures/blocks/linalg_binary_op.png)

The Binary Operations block supports many binary operations, selected using the drop down list. The selected operation expands to one of the sandbox functions below:

### linalg_matrix_add

    linalg_matrix_add(a, b)

Add two matrices

Parameters:

a (matrix): The first matrix
b (matrix): The second matrix

Return (matrix): The sum of the two matrices

### linalg_matrix_subtract

    linalg_matrix_subtract(a, b)

Subtract two matrices

Parameters:

a (matrix): The first matrix
b (matrix): The second matrix

Return (matrix): The result of (a-b)

### linalg_matrix_multiply

    linalg_matrix_multiply(a, b)

Multiply two matrices

Parameters:

a (matrix): The first matrix
b (matrix): The second matrix

Return (matrix): The matrix product of ab

### linalg_elem_add

    linalg_elem_add(a, b)

Add matrices/vectors a and b elementwise

Parameters:

a (array or matrix): The first operand
b (array or matrix): The second operand

Return (array or matrix): The sum of the operands

### linalg_elem_subtract

    linalg_elem_subtract(a, b)

Subtract matrices/vectors b from a elementwise

Parameters:

a (array or matrix): The first operand
b (array or matrix): The second operand

Return (array or matrix): The elementwise result of (a-b)

### linalg_elem_multiply

    linalg_elem_multiply(a, b)

Multiply matrices/vectors a and b elementwise

Parameters:

a (array or matrix): The first operand
b (array or matrix): The second operand

Return (array or matrix): The elementwise product of the operands

### linalg_elem_divide

    linalg_elem_divide(a, b)

Divide matrices/vectors a by b elementwise

Parameters:

a (array or matrix): The first operand
b (array or matrix): The second operand

Return (array or matrix): The elementwise quotient of the operands

### linalg_dot

    linalg_dot(a, b)

Compute dot product of a and b

Parameters:

a (array): The first operand
b (array: The second operand

Return (array): The result of a dot b

### linalg_cross

    linalg_cross(a, b)

Compute cross product of a and b

Parameters:

a (array): The first operand
b (array: The second operand

Return (array): The result of a cross b

### linalg_matrix_solve

    linalg_matrix_solve(A, b)

Solve Ax = b for x, given A and b

Parameters:

A (matrix): The matrix
b (array): The vector

Return (matrix): The solution for x

### linalg_distance

    linalg_distance(a, b)

Compute the distance between two points, the length of (a - b)

Parameters:

* a (array): The first point
* b (array): The second point

Return (number): The distance

### linalg_angle_between

    linalg_angle_between(a, b)

Compute the angle between two vectors in radians, from 0 to pi

Parameters:

* a (array): The first vector
* b (array): The second vector

Return (number): The angle in radians

### linalg_matrix_lstsq

    linalg_matrix_lstsq(A, b)

Solve Ax = b for x in the least squares sense: the x that minimizes the length of (Ax - b). Use this when there
are more equations than unknowns, for example fitting to measurements.

Parameters:

* A (matrix): The matrix
* b (array): The vector

Return (array): The least squares solution for x

## linalg_identity

    linalg_identity(n)

Create an identity matrix

Parameters:

* n (int): The number of rows and columns

Return (matrix): The n x n identity matrix

## linalg_vector_slice

    linalg_vector_slice(a, start, end)

Get part of a vector: the elements from index start up to, but not including, index end. Indexes start at 0.

Parameters:

* a (array): The vector
* start (int): The index of the first element
* end (int): The index after the last element

Return (array): The elements a[start] to a[end-1]

## linalg_concatenate

    linalg_concatenate(a, b)

Join two vectors end to end

Parameters:

* a (array or number): The first vector
* b (array or number): The second vector

Return (array): The elements of a followed by the elements of b

## Matrix Get Row or Column

The row/column drop down selects one of the sandbox functions below:

### linalg_matrix_get_row

    linalg_matrix_get_row(a, i)

Get a row of a matrix. Indexes start at 0.

Parameters:

* a (matrix): The matrix
* i (int): The row index

Return (array): Row i of the matrix

### linalg_matrix_get_column

    linalg_matrix_get_column(a, i)

Get a column of a matrix. Indexes start at 0.

Parameters:

* a (matrix): The matrix
* i (int): The column index

Return (array): Column i of the matrix

## Matrix Set Row or Column

The row/column drop down selects one of the sandbox functions below:

### linalg_matrix_set_row

    linalg_matrix_set_row(a, i, v)

Set a row of a matrix. Returns a copy of the matrix with the change.

Parameters:

* a (matrix): The matrix
* i (int): The row index
* v (array): The new row

Return (matrix): The changed matrix

### linalg_matrix_set_column

    linalg_matrix_set_column(a, i, v)

Set a column of a matrix. Returns a copy of the matrix with the change.

Parameters:

* a (matrix): The matrix
* i (int): The column index
* v (array): The new column

Return (matrix): The changed matrix

## linalg_is_close

    linalg_is_close(a, b, tolerance)

Test if two numbers, vectors or matrices are equal within a tolerance

Parameters:

* a (number, array or matrix): The first input
* b (number, array or matrix): The second input
* tolerance (number): The largest allowed difference between elements

Return (bool): True if every element of a is within tolerance of the matching element of b

## linalg_clip

    linalg_clip(a, lower, upper)

Limit each element to the range lower to upper

Parameters:

* a (number, array or matrix): The input
* lower (number or array): The lower limit
* upper (number or array): The upper limit

Return (number, array or matrix): The input with each element limited to the range

## linalg_interpolate

    linalg_interpolate(a, b, t)

Linear interpolation between a and b: a at t = 0, b at t = 1, and halfway between at t = 0.5

Parameters:

* a (number, array or matrix): The start value
* b (number, array or matrix): The end value
* t (number): The fraction of the way from a to b

Return (number, array or matrix): (1 - t) * a + t * b
