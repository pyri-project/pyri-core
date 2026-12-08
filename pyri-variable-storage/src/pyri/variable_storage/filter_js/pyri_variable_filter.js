// Filters for getf_variable_changes: MongoDB queries, evaluated by mingo (mingo.min.js, loaded first).
//
// The allowed operators are the same as robotraconteur_mcp's conditions (src/condition.ts), so a query is
// accepted or refused the same way in both. Only the operators listed here are allowed, so a filter can never
// run code, and takes time in proportion to its size and the change's: no scripts, no regular expressions, and
// no operators that loop or build arrays, such as $range.

var PYRI_FILTER_ALLOWED = new Set([
    // Query operators
    "$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin", "$and", "$or", "$nor", "$not", "$exists", "$type",
    "$size", "$all", "$elemMatch", "$mod", "$expr",
    // Arithmetic
    "$abs", "$add", "$ceil", "$divide", "$exp", "$floor", "$ln", "$log", "$log10", "$multiply", "$pow", "$round",
    "$sqrt", "$subtract", "$trunc",
    // Comparison
    "$cmp",
    // Conditional
    "$cond", "$ifNull", "$switch",
    // Type
    "$convert", "$isNumber", "$toBool", "$toDate", "$toDecimal", "$toDouble", "$toInt", "$toLong", "$toString",
    // String
    "$concat", "$indexOfBytes", "$ltrim", "$rtrim", "$trim", "$split", "$strcasecmp", "$strLenBytes", "$strLenCP",
    "$substr", "$substrBytes", "$substrCP", "$toLower", "$toUpper",
    // Arrays, without looping over them
    "$arrayElemAt", "$first", "$last", "$indexOfArray", "$isArray", "$slice", "$concatArrays", "$reverseArray",
    "$sum", "$avg", "$min", "$max",
    // Other
    "$literal", "$let", "$getField"
]);

var PYRI_FILTER_REFUSED_HELP = "Filters can use the query operators, and in $expr arithmetic, comparison, logical, " +
    "conditional, type, string, and simple array operators, but not operators that run code, use regular " +
    "expressions, or loop over or build arrays, such as $map, $filter, $reduce, and $range.";

var pyri_filters = new Map();

function pyri_filter_find_refused(x)
{
    if (Array.isArray(x))
    {
        for (var i = 0; i < x.length; i++)
        {
            var found = pyri_filter_find_refused(x[i]);
            if (found) return found;
        }
        return undefined;
    }
    if (typeof x !== "object" || x === null) return undefined;
    for (var k of Object.keys(x))
    {
        if (k.startsWith("$") && !PYRI_FILTER_ALLOWED.has(k)) return k;
        var found2 = pyri_filter_find_refused(x[k]);
        if (found2) return found2;
    }
    return undefined;
}

// Check a filter (JSON text) and return the mingo query. Throws with an explanation if it is not valid
function pyri_filter_make_query(filter_json)
{
    var filter;
    try
    {
        filter = JSON.parse(filter_json);
    }
    catch (e)
    {
        throw new Error("The filter is not valid JSON: " + e.message);
    }
    if (typeof filter !== "object" || filter === null || Array.isArray(filter))
    {
        throw new Error("The filter must be a JSON object: a MongoDB query, such as {\"device\": \"procedure\"}.");
    }
    var refused = pyri_filter_find_refused(filter);
    if (refused)
    {
        var hint = "";
        if (refused.startsWith("$regex"))
        {
            hint = " To match a name in any case, use $expr with $toLower, such as " +
                "{\"$expr\": {\"$eq\": [{\"$toLower\": \"$name\"}, \"pick\"]}}, or to find text within it, " +
                "$indexOfBytes, such as {\"$expr\": {\"$gte\": [{\"$indexOfBytes\": [{\"$toLower\": \"$name\"}, " +
                "\"pick\"]}, 0]}}.";
        }
        throw new Error(refused + " is not allowed in a filter. " + PYRI_FILTER_REFUSED_HELP + hint);
    }
    var query;
    try
    {
        query = new mingo.Query(filter, { scriptEnabled: false });
    }
    catch (e)
    {
        throw new Error("The filter is not a valid MongoDB query: " + e.message);
    }
    return query;
}

// Check a filter (JSON text) and keep it under id
function pyri_filter_compile(id, filter_json)
{
    pyri_filters.set(id, pyri_filter_make_query(filter_json));
}

// Test documents (a JSON array) against a filter used once (a query). Returns a JSON array of booleans
function pyri_filter_query(filter_json, docs_json)
{
    var query = pyri_filter_make_query(filter_json);
    var docs = JSON.parse(docs_json);
    var res = [];
    for (var i = 0; i < docs.length; i++)
    {
        res.push(query.test(docs[i]));
    }
    return JSON.stringify(res);
}

// Test changes (a JSON array) against the filter kept under id. Returns a JSON array of booleans
function pyri_filter_test(id, changes_json)
{
    var query = pyri_filters.get(id);
    var changes = JSON.parse(changes_json);
    var res = [];
    for (var i = 0; i < changes.length; i++)
    {
        res.push(query.test(changes[i]));
    }
    return JSON.stringify(res);
}

function pyri_filter_release(id)
{
    pyri_filters.delete(id);
}
