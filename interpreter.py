program = """
/* will make test program after adding modules
and web IDE with GUI controls */
logval "Hello world";
"""

#TODO before releasing for user feedback:
# > add .md log as a tutorial
# > add libraries
# > create IDE in website (will use this python file) with minimal
#   helpful stuff like prettyprint, expand/collapes blocks, breakpoints,
#   watch window, etc
# > create OS-independent GUI interface (for now on a canvas on the website IDE)

# =============================================================
#  GLOBAL STATE
# =============================================================
VARS         = {}
BLOCKS       = {}
block_counter = 0
VARS["____LOGVALEND"] = '\n'
VARS["true"] = True;    VARS["false"] = False   #still 1 and 0 anyway
VARS["nil"]  = None
DEBUG        = False;   SKIP_ELSE     = False;  SKIP_LOOP     = False
LOCALS       = {}
RETURN_VALUE = None
RETURNING    = False
ERROR_ID     = 0
CURRENT_STMT     = ""
CURRENT_STMT_NUM = 0

FILES                = {}
FILE_HANDLE_COUNTER  = 0
GLOBALS              = {}   # populated after each run_program — used by module system

import re
import random
import time
import js #for later when we use web IDE and pyodide - will access the canvas


# =============================================================
#  BLOCK EXTRACTION
# =============================================================
def extract_blocks(code):
    """replace every { } with a block-id token, recursing into nested blocks"""
    global block_counter
    result = []
    i = 0
    not_in_str = True
    not_in_chr = True
    while i < len(code):
        if code[i] == '"':
            not_in_str = not not_in_str
        if code[i] == '\'':
            not_in_chr = not not_in_chr
        if code[i] == '{' and not_in_str and not_in_chr:
            start = i
            depth = 1
            i += 1
            while i < len(code) and depth > 0:
                if code[i] == '"':
                    not_in_str = not not_in_str
                if code[i] == '\'':
                    not_in_chr = not not_in_chr
                if   code[i] == '{' and not_in_chr and not_in_str:
                    depth += 1
                elif code[i] == '}' and not_in_chr and not_in_str:
                    depth -= 1
                i += 1
            block_content = code[start + 1 : i - 1].strip()
            block_content = extract_blocks(block_content)       # recursion, welcome home 
            # decide type (CODE, OBJ or LIST)
            if ';' in block_content:
                block_type = "CODE"
            elif ( ':' in block_content and #top-level-ness is not a problem since 
                   ',' in block_content or
                   re.search(r'\w+\s*:', block_content) ):
                block_type = "OBJ"
            else:
                block_type = "LIST" #always the default
            block_id = f"____{block_type}_{hash(block_counter)}__"
            BLOCKS[block_id] = block_content
            block_counter += 1
            result.append(block_id)
        else:
            result.append(code[i])
            i += 1
    return ''.join(result)


def preprocess(program):
    code = re.sub(r'/\*.*?\*/', '', program, flags=re.DOTALL)
    code = re.sub(r'//.*?\n', '', code, flags=re.DOTALL)
    code = code.replace('\n', ' ').strip()
    code = extract_blocks(code)
    return code


# =============================================================
#  ACCESS CHAIN  (the star of the show :3)
# =============================================================
# an access chain is a sequence of steps applied left-to-right to a base value
# each step is either:
#   (".",  "fieldname")   – attribute access
#   ("[",  index_expr)    – index access
#
# parse_chain("dawgi.kennel[2].name")
#   -> base="dawgi", steps=[(".", "kennel"), ("[", "2"), (".", "name")]
#
# We use this for both READING and WRITING
# (I say We here and not I because the smartest of all AI, Claude, Grok and catGPT, helped me a LOT with this)

def parse_chain(expr):
    """
    parse a chained access expression into (base, steps)
    base  : str  – the root identifier
    steps : list of (".", field) or ("[", idx_expr)
            Returns None if expr isn't a chain (pure identifier counts as base + []).
    """
    expr = expr.strip()
    # tokenise into segments separated by . and [...]
    # we walk chr by chr to handle nested brackets without crying
    base  = None
    steps = []
    i     = 0
    buf   = ""

    while i <= len(expr):
        ch = expr[i] if i < len(expr) else None

        if ch is None or ch in ('.', '['):
            token = buf.strip()
            buf   = ""
            if base is None:
                ####"""
                ####if not re.fullmatch(r'[a-zA-Z_]\w*', token):
                ####    return None      # not a valid identifier base
                ####"""
                #####we're not doing that
                #####we need to support variables
                #####so base will evaluate the token
                #####error handling for undefined bases can be done in eval_e
                ####base = eval_e(token)
                if not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_]*', token):
                    base = eval_e(token)
                base = token
            # ch tells us what comes next
            if ch == '.':
                i += 1
                # collect identifier after dot
                j = i
                while j < len(expr) and (expr[j].isalnum() or expr[j] == '_'):
                    j += 1
                field = expr[i:j].strip()
                if not field:
                    return None
                steps.append((".", field))
                i = j
                continue
            elif ch == '[':
                # find matching ]
                depth = 1
                i += 1
                j = i
                while j < len(expr) and depth > 0:
                    if   expr[j] == '[': depth += 1
                    elif expr[j] == ']': depth -= 1
                    j += 1
                idx_expr = expr[i:j-1].strip()
                steps.append(("[", idx_expr))
                i = j
                continue
            # ch is None -> end (chain ended obviously)
            break
        else:
            buf += ch
            i   += 1

    if base is None: 
        return None
    return base, steps


def resolve_var(name):
    """look up a plain identifier in LOCALS _then_ VARS"""
    if name == "____UNIX_TIME": return int(time.time())
    if name == "____RND_0_1": return random.random()
    if name == "____GLOBALS": return VARS
    if name == "____LOCALS": return LOCALS
    if name == "____BLOCKS": return BLOCKS
    if name == "true": return True
    if name == "false": return False
    if name == "null": return None
    if name == "clickinput": return []
    if name == "keyinput": return {}
    if name in LOCALS: return LOCALS[name]
    if name in VARS:   return VARS[name]
    return None


def chain_get(base, steps):
    val = eval_e(base)
    if val is None:
        return raise_error(1)

    for kind, key in steps:
        if kind == ".":
            if not isinstance(val, dict):
                return raise_error(2)

            # safer access
            if key not in val:
                return raise_error(3)

            val = val[key]

        elif kind == "[":
            idx = eval_e(key)
            try:
                val = val[int(idx)] if isinstance(val, list) else val[idx]
            except Exception as e:
                return raise_error(4)

    return val


def chain_set(base, steps, value):
    """walk to the second-to-last step, then set the final key"""
    if not steps:
        # plain assignment to base variable
        if base in LOCALS:
            LOCALS[base] = value
        elif base in VARS:
            VARS[base] = value
        else:
            raise_error(1)
            #(may replace with eval_e)
        return

    # walk to parent
    parent = resolve_var(base)
    if parent is None:
        raise_error(1)
        return
    for kind, key in steps[:-1]:
        if kind == ".":
            if key not in parent:
                raise_error(3)
                return
            parent = parent[key]
        elif kind == "[":
            idx = eval_e(key)
            parent = parent[int(idx)] if isinstance(parent, list) else parent[idx]
        if parent is None:
            raise_error(9)

    # set final
    fkind, fkey = steps[-1]
    if fkind == ".":
        if not isinstance(parent, dict):
            raise_error(2)
            return
        parent[fkey] = value
    elif fkind == "[":
        idx = eval_e(fkey)
        parent[int(idx)] = value


def chain_compound(base, steps, op, value):
    """read-modify-write for +=, -=, etc."""
    current = chain_get(base, steps)
    if   op == "+=": result = current + value
    elif op == "-=": result = current - value
    elif op == "*=": result = current * value
    elif op == "/=": result = current / value if value != 0 else float('inf')
    elif op == "%=": result = current % value
    elif op == "^=": result = current ** value
    else: result = value
    chain_set(base, steps, result)


# =============================================================
#  FUNCTION CALLS
# =============================================================
def call_func(func, arg_values, this_obj=None):
    global LOCALS, RETURN_VALUE, RETURNING
    saved_locals = LOCALS.copy()
    LOCALS = {}
    if "closure" in func:
        LOCALS.update(func["closure"])
    for param, val in zip(func["params"], arg_values):
        LOCALS[param] = val
    if this_obj is not None:
        LOCALS["this"] = this_obj
    body   = func["body"]
    result = None
    if body in BLOCKS:
        RETURNING    = False
        RETURN_VALUE = None
        exec_b(BLOCKS[body])
        result = RETURN_VALUE
    else:
        result = eval_e(body)
    LOCALS       = saved_locals
    RETURNING    = False
    RETURN_VALUE = None
    return result


def call_func_custom(func, order_params, alias_params, this_obj=None):
    """call a customparams function — binds ____order_params and ____alias_params as locals"""
    global LOCALS, RETURN_VALUE, RETURNING
    saved_locals = LOCALS.copy()
    LOCALS = {}
    if "closure" in func:
        LOCALS.update(func["closure"])
    LOCALS["____order_params"] = order_params
    LOCALS["____alias_params"] = alias_params
    if this_obj is not None:
        LOCALS["this"] = this_obj
    body   = func["body"]
    result = None
    if body in BLOCKS:
        RETURNING    = False
        RETURN_VALUE = None
        exec_b(BLOCKS[body])
        result = RETURN_VALUE
    else:
        result = eval_e(body)
    LOCALS       = saved_locals
    RETURNING    = False
    RETURN_VALUE = None
    return result


# =============================================================
#  SPLIT TOP-LEVEL  (respects parens, ignores block ids)
# =============================================================
def split_top(expr, operators, right_assoc=False):
    expr = expr.strip()
    if not expr:
        return None
    paren_depth   = 0
    bracket_depth = 0
    best_pos    = -1
    best_op     = None
    best_op_len = 0
    in_str_double = False
    in_str_single = False
    i = 0
    while i < len(expr):
        ch = expr[i]
        if ch == '"' and not in_str_single:
            in_str_double = not in_str_double
        elif ch == "'" and not in_str_double:
            in_str_single = not in_str_single
        if not in_str_double and not in_str_single:
            if   ch == ')': paren_depth   += 1
            elif ch == '(': paren_depth   -= 1
            elif ch == ']': bracket_depth += 1
            elif ch == '[': bracket_depth -= 1
            if paren_depth == 0 and bracket_depth == 0:
                for op in operators:
                    op_len = len(op)
                    if i - op_len + 1 >= 0 and expr[i - op_len + 1:i + 1] == op:
                        if best_pos == -1 or (not right_assoc and (i - op_len + 1) > best_pos):
                            best_pos    = i - op_len + 1
                            best_op     = op
                            best_op_len = op_len
                        break
        i += 1
    if best_pos == -1:
        return None
    left  = expr[:best_pos].strip()
    right = expr[best_pos + best_op_len:].strip()
    return left, best_op, right


def eval_i(inp):
    m = re.fullmatch(r"[+-]?\d+(\.\d+)?", inp)
    if m:
        return float(inp) if '.' in inp else int(inp)
    return inp


# =============================================================
#  SPLIT ARGS  (comma-split respecting parens and block ids)
# =============================================================
def split_args(s):
    """Split a comma-separated arg string, ignoring commas inside (), [], strings, chars."""
    args          = []
    paren_depth   = 0
    bracket_depth = 0
    in_str_double = False
    in_str_single = False
    buf           = ""
    for ch in s:
        if ch == '"' and not in_str_single:
            in_str_double = not in_str_double
        elif ch == "'" and not in_str_double:
            in_str_single = not in_str_single
        if not in_str_double and not in_str_single:
            if   ch == '(': paren_depth   += 1
            elif ch == ')': paren_depth   -= 1
            elif ch == '[': bracket_depth += 1
            elif ch == ']': bracket_depth -= 1
        if ch == ',' and paren_depth == 0 and bracket_depth == 0 and not in_str_double and not in_str_single:
            args.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        args.append(buf.strip())
    return args
    return args



# =============================================================
#  ERROR HANDLING 
# =============================================================
ERROR_MESSAGES = {
    # --- basic errors ---
    1:  "undefined variable",
    2:  "field access on non-object",
    3:  "field not found",
    4:  "index error",
    5:  "value is not callable",
    6:  "wrong number of arguments",
    7:  "failed to parse expression",
    8:  "object literal missing colon",
    9:  "nil in chain during assignment",
    # --- file errors ---
    10: "file not found or cannot be opened",
    11: "invalid file handle",
    12: "file write error",
    13: "file read error",
    14: "invalid file mode",
    15: "operation on already-closed file",
    # --- directory errors ---
    16: "directory not found",
    17: "path already exists",
    18: "directory not empty",
    19: "permission denied",
    20: "invalid path",
}

def raise_error(error_id):
    global ERROR_ID
    ERROR_ID = error_id
    return None

def format_error():
    desc = ERROR_MESSAGES.get(ERROR_ID, "unknown error")
    w    = 75
    bar  = "═" * w
    print(f"\n╔{bar}╗")
    title = "  💀 CARTWHEEL BLEW UP"
    print(f"║{title}{' ' * (w - len(title))}║")
    print(f"╠{bar}╣")
    print(f"║  line {CURRENT_STMT_NUM:<6} error #{ERROR_ID}: {desc:<{w - 22}}║")
    print(f"║  ➤  {CURRENT_STMT[:w - 5]:<{w - 5}}║")
    print(f"╚{bar}╝\n")



# =============================================================
#  NATIVE PRIMITIVE METHODS
# =============================================================

import copy as _copy

def _tonum(s, base):
    """parse a base-n string with optional mantissa e exponent notation"""

    s = s.strip()
    if 'e' in s:
        mant_s, exp_s = s.split('e', 1)
    else:
        mant_s, exp_s = s, None

    def parse_nonfrac(digits, b):
        result = 0
        for ch in digits:
            d = int(ch, 36)
            result = result * b + d
        return result

    def parse_frac(digits, b):
        result = 0.0
        for i, ch in enumerate(digits):
            d = int(ch, 36)
            result += d / (b ** (i + 1))
        return result

    def parse_part(s, b):
        if '.' in s:
            int_s, frac_s = s.split('.', 1)
            return parse_nonfrac(int_s, b) + parse_frac(frac_s, b) if int_s else parse_frac(frac_s, b)
        return parse_nonfrac(s, b)

    mantissa = parse_part(mant_s, base)
    if exp_s is not None:
        exponent = parse_part(exp_s, base)
        return mantissa * (base ** exponent)
    return mantissa


def _tostr(n, use_exp):
    if use_exp:
        if n == 0:
            return "0e0"
        import math
        exp = int(math.floor(math.log10(abs(n))))
        mant = n / (10 ** exp)
        mant_s = f"{mant:.10g}"
        return f"{mant_s}e{exp}"
    else:
        # strip trailing zeros for floats
        if isinstance(n, float) and n == int(n):
            return str(int(n))
        return str(n)


def _num_to_base_str(n, base):
    """convert int or float to base string using exponential notation for floats"""
    if isinstance(n, float):
        import math
        if n == 0:
            return "0.0e0"
        exp = 0
        m = n
        while abs(m) >= base:
            m /= base
            exp += 1
        while abs(m) < 1 and m != 0:
            m *= base
            exp -= 1
        # convert mantissa to base string
        int_part = int(m)
        frac     = m - int_part
        digits   = "0123456789abcdef"
        int_s    = digits[int_part] if base <= 16 else str(int_part)
        frac_s   = ""
        for _ in range(10):
            frac *= base
            d     = int(frac)
            frac_s += digits[d] if base <= 16 else str(d)
            frac  -= d
            if frac == 0:
                break
        mantissa_s = f"{int_s}.{frac_s}" if frac_s else int_s
        exp_s = _num_to_base_str(exp, base) if isinstance(exp, int) else str(exp)
        return f"{mantissa_s}e{exp_s}"
    else:
        # integer
        n = int(n)
        if n == 0: return "0"
        digits  = "0123456789abcdef"
        neg     = n < 0
        n       = abs(n)
        result  = []
        while n:
            result.append(digits[n % base] if base <= 16 else str(n % base))
            n //= base
        if neg: result.append('-')
        return ''.join(reversed(result))

#insert list in list
def insert(list1, list2, index):
    for n in list2[::-1]:
        list1.insert(index, n)
    return list1


# remove first occurrence of a substring
def remfirst(str_, sub):
    boundary = len(str_) - len(sub)
    removed = 0
    alr_removed = False
    new_str = ""

    for n in range(len(str_)):
        if (
            n <= boundary and
            str_[n : n + len(sub)] == sub and
            not alr_removed
        ):
            removed = len(sub)
            alr_removed = True

        if removed == 0:
            new_str += str_[n]
        else:
            removed -= 1

    return new_str

# registry: type -> method_name -> (params, handler)
# handler(self_val, *args) -> return value
NATIVE_METHODS = {
    "range": { #clean enough since ranges aren't very "important" (functional) data types (but yes of course they are very important)
        "isnull": ([], lambda v, *a: 0),
        "exists": ([], lambda v, *a: 1),
        "start": ([], lambda v, *a: v.start),
        "end":   ([], lambda v, *a: v.stop - v.step),
        "step":  ([], lambda v, *a: v.step),
        "copy":  ([], lambda v, *a: range(v.start, v.stop, v.step)),
        "hash":  ([], lambda v, *a: hash(v)),
        "type":  ([], lambda v, *a: "__py_range"),
        "specifictype": ([], lambda v, *a: "__py_range_mutable"),
    },
    #the otehrs are long and will be longer as I spam updates
    "list": {
        #null check
        "isnull": ([], lambda v, *a: 0), #0 = false
        #existence check
        "exists": ([], lambda v, *a: 1), #1 = true
        
        #return length of list
        "len":  ([], lambda v, *a: len(v)),
        
        #add item to end of list and return list
        "appenditem": (["x"], lambda v, *a: v.append(a[0]) or v),
        #insert item btw list and return list
        "insertitem": (["i", "v"],
                       lambda v, *a: (v.insert(a[0], a[1]),
                                      v)[-1] ),
        
        #extend list
        "appendextension": (["x"], lambda v, *a: v.extend(a[0]) or v),
        #extend list in betweeen
        "insertextension": (["i", "l"], lambda v, *a: insert(v, a[1], a[0]) ),
        
        #return and delete last item from list
        "dellast":  ([], lambda v, *a: v.pop()),
        #return and delete item in btw list
        "delitem":  (["i"], lambda v, *a: v.pop(a[0])),
        
        #extraction of sub-lists
        #`left`, `mid`, `right` are like the VB functions eg. `var first_two = my_list.left(2);`, `_4th_to_8th = my_list.mid(4, 5);`, etc.
        "left": (["len"], lambda v, *a: v[:a[0]] ),
        "right": (["len"], lambda v, *a: v[-1-a[0]:]),
        "mid": (["start", "len"], lambda v, *a: v[a[0]:a[0]+a[1]] ),
        #`slice` is like python slicing eg. `mid_4_len_3 = my_list.slice(4:6);` (reminder - both values in ranges are inclusive)
        "slice": (["range"], lambda v, *a: v[a[0].start:a[0].stop:a[0].step]),

        #inside check (we still have `inside` keyword tho)
        "has":  (["x"], lambda v, *a: a[0] in v),
        
        #reverse order and return
        "rev":  ([], lambda v, *a: list(reversed(v))),
        
        #deep copy and return
        "copy": ([], lambda v, *a: _copy.deepcopy(v)),

        #make tuple
        "immutable": ([], lambda v, *a: tuple(v) ),
        
        #hash and return
        "hash": ([], lambda v, *a: hash(v)),

        "type": ([], lambda v, *a: "list"),
        "specifictype": ([], lambda v, *a: "ptr_array_mutable"),
    },
    "str": {
        #null check
        "isnull": ([], lambda v, *a: 0), #0 = false
        #existence check
        "exists": ([], lambda v, *a: 1), #1 = true
        
        #return length
        "len":   ([], lambda v, *a: len(v)),
        
        #capitlaise all letters and return
        "upper": ([], lambda v, *a: v.upper()),
        
        #uncapitalise all letters and return
        "lower": ([], lambda v, *a: v.lower()),

        #extraction of sub-strings
        #`left`, `mid`, `right` are like the VB functions eg. `var abc = abcdefg.left(3);`, `bcd = abcdefgh.mid(2, 3);`, etc.
        "left": (["len"], lambda v, *a: v[: a[0] ] ),
        "right": (["len"], lambda v, *a: v[ -1-a[0] :]),
        "mid": (["start", "len"], lambda v, *a: v[ a[0] : a[0]+a[1] ] ),
        #`slice` is like python slicing eg. `cde = abcdefgh.slice(2:4);` (reminder - both values in ranges are inclusive)
        "slice": (["range"], lambda v, *a: v[ a[0].start : a[0].stop : a[0].step ] ),
   
        #split at a separator
        "split": (["sep"], lambda v, *a: v.split(a[0])),
        
        #replace a given substring
        "sub": (["to_sub", "new"], lambda v, *a: v.replace(a[0], a[1])),
        #remove all occurences of a given substring
        "delall": (["todel"], lambda v, *a: v.replace(a[0], '')),
        #remove first occurence, starting from left
        "delfirst": (["todel"], lambda v, *a: v.replace(a[0], '', 1)),
        
        #inside check
        "has":   (["x"], lambda v, *a: a[0] in v),
        
        #copy and return
        "copy":  ([], lambda v, *a: str(v)),
        
        #convert to number with given base
        "tonum": (["n"], lambda v, *a: _tonum(v, int(a[0]))),
        
        #hash and return
        "hash": ([], lambda v, *a: hash(v)),

        "type": ([], lambda v, *a: "str"),
        "specifictype": ([], lambda v, *a: "chr_array_immutable"),
    },
    "num": {
        #null check
        "isnull": ([], lambda v, *a: 0), #0 = false
        #existence check
        "exists": ([], lambda v, *a: 1), #1 = true
        
        #convert to hexadecimal string
        "hex":   ([], lambda v, *a: _num_to_base_str(v, 16)),
        #convert to binary string
        "bin":   ([], lambda v, *a: _num_to_base_str(v, 2)),
        
        #absolute value
        "abs":   ([], lambda v, *a: abs(v)),
        
        #binary and operation
        "binand": (["x"], lambda v, *a: v & a[0]),
        #binary or operation
        "binor": (["x"], lambda v, *a: v | a[0]),
        #binary xor operation
        "binxor": (["x"], lambda v, *a: v ^ a[0]),
        
        #copy
        "copy":  ([], lambda v, *a: v + 0),
        
        #convert to string (can force exponential notation)
        "tostr": (["exp"], lambda v, *a: _tostr(v, a[0])),
        
        #hash and return
        "hash": ([], lambda v, *a: hash(v)),

        "type": ([], lambda v, *a: "num"),
        "specifictype": ([], lambda v, *a: "float" if isinstance(v, float) else ("bool" if v in [0, 1] else "int") ),
    },
    "obj": {
        #null check
        "isnull": ([], lambda v, *a: 0), #0 = false
        #existence check
        "exists": ([], lambda v, *a: 1), #1 = true
        
        #return all attribute names
        "attrs": ([], lambda v, *a: list(v.keys())),
        #get attr if existing otherwise return null
        "attr": (["name"], lambda v, *a: v.get(a[0], None)),
        #return all attribute values
        "attrvals": ([], lambda v, *a: list(v.values())),
        
        #inside check
        "hasattr":  (["k"], lambda v, *a: a[0] in v),
        
        #deep copy
        "copy": ([], lambda v, *a: _copy.deepcopy(v)),
        
        #hash and return
        "hash": ([], lambda v, *a: hash(v)),
    },
    None: {
        #null check
        "isnull": ([], lambda v, *a: 1), #1 = true
        #existence check
        "exists": ([], lambda v, *a: 0), #0 = false
        
        "type": ([], lambda v, *a: "null"),
        "specifictype": ([], lambda v, *a: "__py_none"),
    }
}

def get_type_key(val):
    if isinstance(val, list):               return "list"
    if isinstance(val, str) and len(val)>1: return "str"
    if isinstance(val, str) and len(val)<2: return "chr"
    if isinstance(val, (int, float)):       return "num"
    if isinstance(val, dict):               return "obj"
    if isinstance(val, range):              return "range"
    return None

def dispatch_native(val, method, args):
    tk = get_type_key(val)
    if tk is None or tk not in NATIVE_METHODS:
        return raise_error(2)
    methods = NATIVE_METHODS[tk]
    if method not in methods:
        return raise_error(3)
    params, handler = methods[method]
    if len(args) != len(params):
        return raise_error(6)
    return handler(val, *args)

# =============================================================
#  EVAL EXPRESSION
# =============================================================
def eval_e(expr):
    global VARS, LOCALS
    expr = expr.strip()
    if not expr:
        return None

    # --- double-quoted string (highest priority, in case we find characters like + between) ---
    m = re.fullmatch(r'"([^"\\]*(?:\\.[^"\\]*)*)"', expr)
    if m:
        s = m.group(1).replace("\\n", '\n').replace("\\t", '\t')
        return s

    # --- single-quoted char ---
    m = re.fullmatch(r"'((?:[^'\\]|\\.)*)'", expr)
    if m:
        return m.group(1)

    # --- keywords ---
    if expr == "emptylist": return []
    if expr == "emptystr":  return ""
    if expr == "emptyobj":  return {}
    if expr == "feedval":
        try:    return eval_i(input())
        except: return ""
    if expr == "None":      return None
    if expr == "true":      return 1
    if expr == "false":     return 0

    # --- numeric literal ---
    m = re.fullmatch(r"[+-]?\d+(\.\d+)?", expr)
    if m:
        return float(expr) if '.' in expr else int(expr)

    # --- OBJ block:  {name: "Rex", bark: "Woof"}, {ID: 432, gun: "bazooka"}, etc. ---
    if expr.startswith("____OBJ_") and expr.endswith("__"):
        content = BLOCKS.get(expr, "")
        obj = {}
        if content.strip():
            # split by comma at top level
            pairs = split_args(content)
            for pair in pairs:
                pair = pair.strip()
                colon = pair.find(':')
                if colon == -1:
                    return raise_error(8)
                key = pair[:colon].strip()
                val = eval_e(pair[colon+1:].strip())
                obj[key] = val
        return obj

    # --- LIST block ---
    if expr.startswith("____LIST_") and expr.endswith("__"):
        content = BLOCKS.get(expr, "")
        if not content.strip():
            return []
        items = split_args(content)
        return [eval_e(it) for it in items]

    # --- CODE block used as expression (rare, just exec it) ---
    if expr.startswith("____CODE_") and expr.endswith("__"):
        exec_b(BLOCKS[expr])
        return None

    # --- range literal  start:stop  or  start:stop:step ---
    # only if no dots/brackets (avoid confusion with chains)
    if ':' in expr and '.' not in expr and '[' not in expr:
        parts = [p.strip() for p in expr.split(':')]
        if all(parts):
            try:
                if len(parts) == 2:
                    return range(int(eval_e(parts[0])), int(eval_e(parts[1])))
                elif len(parts) == 3:
                    return range(int(eval_e(parts[0])), int(eval_e(parts[1])), int(eval_e(parts[2])))
            except:
                pass   # fall through to operator parsing

    # --- fully parenthesised ---
    if expr.startswith('(') and expr.endswith(')'):
        level = 0
        wrapped = True
        for i, c in enumerate(expr):
            if c == '(': level += 1
            elif c == ')': level -= 1
            if level == 0 and i < len(expr) - 1:
                wrapped = False; break
        if wrapped:
            return eval_e(expr[1:-1])

    # --- normalise multi-char operators to single unicode tokens ---
    expr = expr.replace("~&|", '⨁')
    expr = expr.replace("==",  '≡')
    expr = expr.replace("~=",  '≠')
    expr = expr.replace(">=",  '≥')
    expr = expr.replace("<=",  '≤')
    expr = expr.replace("&&",  '∩')
    expr = expr.replace("~~",  '∽')
    expr = re.sub(r'\binside\b', '⊂', expr)

    # --- binary operators, lowest to highest precedence ---
    res = split_top(expr, ['≡', '≠', '≥', '≤', '<', '>'])
    if res:
        l, op, r = res
        lv, rv = eval_e(l), eval_e(r)
        if op == '≡': return 1 if lv == rv else 0
        if op == '≠': return 1 if lv != rv else 0
        if op == '≥': return 1 if lv >= rv else 0
        if op == '≤': return 1 if lv <= rv else 0
        if op == '<':  return 1 if lv < rv  else 0
        if op == '>':  return 1 if lv > rv  else 0

    res = split_top(expr, ['+', '-', '|', '%', '⨁', '⊂'])
    if res:
        l, op, r = res
        if op == '-' and l.strip() == '': return -eval_e(r)  # unary minus
        lv, rv = eval_e(l), eval_e(r)
        if op == '+':
            if isinstance(lv, (int, float)) and isinstance(rv, (int, float)):
                return lv + rv
            elif isinstance(lv, list):
                c = lv.copy(); c.append(rv); return c
            elif isinstance(rv, list):
                c = rv.copy(); c.append(lv); return c
            else:
                return str(lv) + str(rv)
        if op == '-':  return lv - rv
        if op == '|':  return int(lv) | int(rv)
        if op == '%':  return lv % rv
        if op == '⨁': return int(lv) ^ int(rv)
        if op == '⊂': return int(lv in rv)

    res = split_top(expr, ['*', '/', '&', '∩'])
    if res:
        l, op, r = res
        lv, rv = eval_e(l), eval_e(r)
        if op == '*': return lv * rv
        if op == '/': return lv / rv if rv != 0 else float('inf')
        if op == '&': return int(bool(lv) and bool(rv))
        if op == '∩': return int(rv) & int(lv)

    res = split_top(expr, ['^'], right_assoc=True)
    if res:
        l, _, r = res
        return eval_e(l) ** eval_e(r)

    # --- unary ---
    if expr.startswith('~'):  return 1 - eval_e(expr[1:].strip())
    if expr.startswith('-'):  return   -eval_e(expr[1:].strip())
    if expr.startswith('∽'): return   -eval_e(expr[1:].strip()) - 1

    # --- chained access / call: lowest priority so operators win ---
    chain_result = try_eval_chain(expr)
    if chain_result is not None:
        val, end_pos = chain_result
        if end_pos >= len(expr.rstrip()):
            return val

    # --- plain identifier ---
    if re.fullmatch(r'[a-zA-Z_]\w*', expr):
        v = resolve_var(expr)
        #if v is not None:
        return v
        #return raise_error(1)
    
        #I have commented out all "throw up at None" code so we can easily check for variables' existence without the interpreter crying on None

    return raise_error(7)


# =============================================================
#  FILE I/O
# =============================================================
FILE_KEYWORDS = {"fopen", "fclose", "fread", "freadline", "freadchar",
                 "fwrite", "fwriteline", "fwritebin", "feof"}

def dispatch_file(func, args):
    global FILES, FILE_HANDLE_COUNTER

    if func == "fopen":
        if len(args) != 2: return raise_error(6)
        path, mode = str(args[0]), str(args[1])
        if mode not in ("r", "w", "a", "r+", "rb", "wb"): return raise_error(14)
        try:
            f      = open(path, mode)
            handle = f"__fh_{FILE_HANDLE_COUNTER}__"
            FILE_HANDLE_COUNTER += 1
            FILES[handle] = {"file": f, "mode": mode, "path": path}
            return handle
        except FileNotFoundError: return raise_error(10)
        except Exception:         return raise_error(10)

    if func == "fclose":
        if len(args) != 1: return raise_error(6)
        handle = args[0]
        if handle not in FILES: return raise_error(11)
        try:
            FILES[handle]["file"].close()
            del FILES[handle]
        except: return raise_error(15)
        return None

    if func == "fread":
        if len(args) != 1: return raise_error(6)
        handle = args[0]
        if handle not in FILES: return raise_error(11)
        try:    return FILES[handle]["file"].read()
        except: return raise_error(13)

    if func == "freadline":
        if len(args) != 1: return raise_error(6)
        handle = args[0]
        if handle not in FILES: return raise_error(11)
        try:
            line = FILES[handle]["file"].readline()
            return line if line else None   # nil = EOF
        except: return raise_error(13)

    if func == "freadchar":
        if len(args) != 1: return raise_error(6)
        handle = args[0]
        if handle not in FILES: return raise_error(11)
        try:
            ch = FILES[handle]["file"].read(1)
            return ch if ch else None       # nil = EOF
        except: return raise_error(13)

    if func == "fwrite":
        if len(args) != 2: return raise_error(6)
        handle, data = args[0], args[1]
        if handle not in FILES: return raise_error(11)
        try:    FILES[handle]["file"].write(str(data)); return None
        except: return raise_error(12)

    if func == "fwriteline":
        if len(args) != 2: return raise_error(6)
        handle, data = args[0], args[1]
        if handle not in FILES: return raise_error(11)
        try:    FILES[handle]["file"].write(str(data) + "\n"); return None
        except: return raise_error(12)

    if func == "fwritebin":
        if len(args) != 2: return raise_error(6)
        handle, data = args[0], args[1]
        if handle not in FILES: return raise_error(11)
        try:
            bdata = bytes(int(b) for b in data) if isinstance(data, list) else bytes([int(data)])
            FILES[handle]["file"].write(bdata); return None
        except: return raise_error(12)

    if func == "feof":
        if len(args) != 1: return raise_error(6)
        handle = args[0]
        if handle not in FILES: return raise_error(11)
        f   = FILES[handle]["file"]
        pos = f.tell()
        ch  = f.read(1)
        if ch == "": return 1
        f.seek(pos)
        return 0

    return raise_error(7)


# =============================================================
#  DIRECTORY I/O
# =============================================================
import os as _os

DIR_KEYWORDS = {"mkdir", "rmdir", "listdir", "pathexists", "isfile",
                "isdir", "getcwd", "chdir", "fremove", "frename"}

def dispatch_dir(func, args):
    try:
        if func == "mkdir":
            if len(args) != 1: return raise_error(6)
            if _os.path.exists(str(args[0])): return raise_error(17)
            _os.makedirs(str(args[0])); return None

        if func == "rmdir":
            if len(args) != 1: return raise_error(6)
            path = str(args[0])
            if not _os.path.isdir(path): return raise_error(16)
            try:    _os.rmdir(path); return None
            except OSError: return raise_error(18)

        if func == "listdir":
            if len(args) != 1: return raise_error(6)
            path = str(args[0])
            if not _os.path.isdir(path): return raise_error(16)
            return _os.listdir(path)

        if func == "pathexists":
            if len(args) != 1: return raise_error(6)
            return 1 if _os.path.exists(str(args[0])) else 0

        if func == "isfile":
            if len(args) != 1: return raise_error(6)
            return 1 if _os.path.isfile(str(args[0])) else 0

        if func == "isdir":
            if len(args) != 1: return raise_error(6)
            return 1 if _os.path.isdir(str(args[0])) else 0

        if func == "getcwd":
            if len(args) != 0: return raise_error(6)
            return _os.getcwd()

        if func == "chdir":
            if len(args) != 1: return raise_error(6)
            path = str(args[0])
            if not _os.path.isdir(path): return raise_error(16)
            _os.chdir(path); return None

        if func == "fremove":
            if len(args) != 1: return raise_error(6)
            path = str(args[0])
            if not _os.path.isfile(path): return raise_error(10)
            _os.remove(path); return None

        if func == "frename":
            if len(args) != 2: return raise_error(6)
            _os.rename(str(args[0]), str(args[1])); return None

    except PermissionError: return raise_error(19)
    except Exception:       return raise_error(20)

    return raise_error(7)


def try_eval_chain(expr):
    expr = expr.strip()

    m = re.match(r'^([a-zA-Z_]\w*)', expr)
    if not m:
        return None

    base = m.group(1)
    pos  = m.end()

    # --- file / directory keyword functions ---
    if (base in FILE_KEYWORDS or base in DIR_KEYWORDS) and pos < len(expr) and expr[pos] == '(':
        depth = 1
        j = pos + 1
        while j < len(expr) and depth > 0:
            if   expr[j] == '(': depth += 1
            elif expr[j] == ')': depth -= 1
            j += 1
        args_str       = expr[pos+1:j-1].strip()
        raw_args       = split_args(args_str) if args_str else []
        evaluated_args = [eval_e(a) for a in raw_args]
        dispatcher     = dispatch_file if base in FILE_KEYWORDS else dispatch_dir
        return (dispatcher(base, evaluated_args), j)

    # silently bail if base var doesn't exist — not our chain to handle \('_')/
    current = resolve_var(base)
    if current is None:
        return None

    is_chain = False
    this_obj = None  # tracks last object descended into, for 'this' binding

    while pos < len(expr):
        ch = expr[pos]

        # --- field access:  .field ---
        if ch == '.':
            pos += 1
            m2 = re.match(r'([a-zA-Z_]\w*)', expr[pos:])
            if not m2:
                return None
            field = m2.group(1)
            pos  += m2.end()

            if not isinstance(current, dict):
                # primitive method — must be immediately called
                tk = get_type_key(current)
                if tk and field in NATIVE_METHODS.get(tk, {}):
                    # peek ahead for the call parens
                    if pos < len(expr) and expr[pos] == '(':
                        depth = 1
                        j = pos + 1
                        while j < len(expr) and depth > 0:
                            if   expr[j] == '(': depth += 1
                            elif expr[j] == ')': depth -= 1
                            j += 1
                        args_str = expr[pos+1:j-1].strip()
                        pos = j
                        raw_args = split_args(args_str) if args_str else []
                        evaluated_args = [eval_e(a) for a in raw_args]
                        current  = dispatch_native(current, field, evaluated_args)
                        this_obj = None
                        is_chain = True
                        continue
                    else:
                        # accessed without calling — error
                        return (raise_error(5), pos)
                return (raise_error(2), pos)

            if field not in current:
                # might be a native obj method
                if field in NATIVE_METHODS.get("obj", {}):
                    if pos < len(expr) and expr[pos] == '(':
                        depth = 1
                        j = pos + 1
                        while j < len(expr) and depth > 0:
                            if   expr[j] == '(': depth += 1
                            elif expr[j] == ')': depth -= 1
                            j += 1
                        args_str = expr[pos+1:j-1].strip()
                        pos = j
                        raw_args = split_args(args_str) if args_str else []
                        evaluated_args = [eval_e(a) for a in raw_args]
                        current  = dispatch_native(current, field, evaluated_args)
                        this_obj = None
                        is_chain = True
                        continue
                    else:
                        return (raise_error(5), pos)
                return (raise_error(3), pos)
            this_obj = current
            current  = current[field]
            is_chain = True

        # --- index access:  [expr] ---
        elif ch == '[':
            depth = 1
            j = pos + 1
            while j < len(expr) and depth > 0:
                if   expr[j] == '[': depth += 1
                elif expr[j] == ']': depth -= 1
                j += 1
            idx_expr = expr[pos+1:j-1].strip()
            pos = j
            idx = eval_e(idx_expr)
            try:
                current = current[int(idx)] if isinstance(current, list) else current[idx]
            except Exception as e:
                return (raise_error(4), pos)
            this_obj = None  # indexing resets method owner
            is_chain = True

        # --- call:  (args) ---
        elif ch == '(':
            depth = 1
            j = pos + 1
            while j < len(expr) and depth > 0:
                if   expr[j] == '(': depth += 1
                elif expr[j] == ')': depth -= 1
                j += 1
            args_str = expr[pos+1:j-1].strip()
            pos = j
            if not isinstance(current, dict) or "params" not in current:
                return (raise_error(5), pos)
            raw_args = split_args(args_str) if args_str else []
            if current["params"] == "🤪":
                # customparams function — parse aliasfor / positional args
                order_params = []
                alias_params = {}
                for arg in raw_args:
                    ma = re.match(r'^([a-zA-Z_]\w*)\s+aliasfor\s+(.+)$', arg.strip())
                    if ma:
                        alias_params[ma.group(1)] = eval_e(ma.group(2).strip())
                    else:
                        order_params.append(eval_e(arg.strip()))
                current = call_func_custom(current, order_params, alias_params, this_obj=this_obj)
            else:
                if len(raw_args) != len(current["params"]):
                    return (raise_error(6), pos)
                evaluated_args = [eval_e(a) for a in raw_args]
                # this_obj is naturally the last object we descended into — no re-parsing needed
                current  = call_func(current, evaluated_args, this_obj=this_obj)
            this_obj = None
            is_chain = True

        else:
            break

    if not is_chain:
        return None

    return (current, pos)



# =============================================================
#  EXEC BLOCK
# =============================================================
def exec_b(block_code):
    global SKIP_LOOP, RETURN_VALUE, RETURNING, ERROR_ID
    if not block_code:
        return None
    sub_stmts = [s.strip() for s in block_code.split(';') if s.strip()]
    for sub in sub_stmts:
        if sub in ("passout", "nextiter"):
            return None
        if sub == "breakout":
            SKIP_LOOP = True
            return None
        if sub.startswith("return"):
            ret_expr     = sub[6:].strip()
            RETURN_VALUE = eval_e(ret_expr) if ret_expr else None
            RETURNING    = True
            return None
        exec_s(sub)
        if ERROR_ID:   format_error(); return None
        if SKIP_LOOP:  return None
        if RETURNING:  return None


# =============================================================
#  EXEC STATEMENT
# =============================================================
def exec_s(stmt):
    global VARS, SKIP_ELSE, SKIP_LOOP, LOCALS, RETURN_VALUE, RETURNING, ERROR_ID
    stmt = stmt.strip()
    if not stmt:
        return None

    # === inline control flow ===
    if stmt == "pass":      return None
    if stmt == "passout":   return None
    if stmt == "nextiter":  return None
    if stmt == "breakout":
        SKIP_LOOP = True
        return None
    if stmt.startswith("return"):
        ret_expr     = stmt[6:].strip()
        RETURN_VALUE = eval_e(ret_expr) if ret_expr else None
        RETURNING    = True
        return None

    # === include "module.cw" — merge module vars into current scope ===
    m = re.match(r'^include\s+"([^"]+)"$', stmt)
    if m:
        try:
            module_vars = _run_isolated(open(m.group(1)).read())
            VARS.update({k: v for k, v in module_vars.items() if not k.startswith("____")})
        except FileNotFoundError: raise_error(10)
        return None

    # === load "module.cw" into namespace ===
    m = re.match(r'^load\s+"([^"]+)"\s+into\s+([a-zA-Z_]\w*)$', stmt)
    if m:
        try:
            module_vars = _run_isolated(open(m.group(1)).read())
            VARS[m.group(2)] = {k: v for k, v in module_vars.items() if not k.startswith("____")}
        except FileNotFoundError: raise_error(10)
        return None

    # === bare string literal = comment ===
    if re.fullmatch(r'"[^"]*"', stmt):
        return None

    # === executesomepythonbcozobamahavedih "python code" ===
    if stmt.startswith("executesomepythonbcozobamahavedih "):
        m = re.match(r'^executesomepythonbcozobamahavedih\s+"([^"]*)"$', stmt)
        if m:
            exec(m.group(1), globals())
        else:
            print("ERROR: executesomepythonbcozobamahavedih expects a string literal after it. If you discovered this keyowrd, congratulations🙏")
            exit(1)
        return None

    # === func definition ===
    if stmt.startswith("func "):
        m = re.match(r'^func\s+(\w+)\s+customparams\s*=\s*(.+)$', stmt)
        if m:
            fname = m.group(1)
            body  = m.group(2).strip()
            VARS[fname] = {"params": "🤪", "body": body}
            if DEBUG: print(f"func '{fname}' defined with customparams")
            return None
        m = re.match(r'^func\s+(\w+)\s*\(([^)]*)\)\s*=\s*(.+)$', stmt)
        if m:
            fname  = m.group(1)
            params = [p.strip() for p in m.group(2).split(',') if p.strip()]
            body   = m.group(3).strip()
            VARS[fname] = {"params": params, "body": body}
            if DEBUG: print(f"func '{fname}' defined with params {params}")
        else:
            print("ERROR: Invalid func syntax")
        return None

    # === actionattr obj.method(params) = body ===
    if stmt.startswith("actionattr "):
        m = re.match(
            r'^actionattr\s+([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*|\[\s*.+?\s*\])*)'
            r'\s*\(([^)]*)\)\s*=\s*(.+)$',
            stmt
        )
        if m:
            target_expr = m.group(1).strip()
            params      = [p.strip() for p in m.group(2).split(',') if p.strip()]
            body        = m.group(3).strip()

            parsed = parse_chain(target_expr)
            if parsed is None or not parsed[1]:
                return raise_error(7)

            base, steps = parsed

            if steps[-1][0] != ".":
                print("ERROR: final step must be a field")
                return None

            method_name = steps[-1][1]
            owner       = chain_get(base, steps[:-1])

            if not isinstance(owner, dict):
                print("ERROR: target is not object")
                return None

            #NO OWNER ANYMORE
            func = {"params": params, "body": body}
            owner[method_name] = func

        else:
            print("ERROR: Invalid actionattr syntax")

        return None

    # === delattr field from obj ===
    m = re.match(r'^delattr\s+(\w+)\s+from\s+(\w+)$', stmt)
    if m:
        field   = m.group(1)
        objname = m.group(2)
        obj     = resolve_var(objname)
        if isinstance(obj, dict):
            obj.pop(field, None)
        else:
            raise_error(2)
        return None

    # === if ===
    if stmt.startswith("if "):
        start = stmt.find('(')
        end   = stmt.find(')', start)
        if start == -1 or end == -1:
            print("ERROR: if missing parentheses")
            return None
        cond_str  = stmt[start+1:end].strip()
        then_part = stmt[end+1:].strip().rstrip(';').strip()
        if eval_e(cond_str) == 1:
            exec_s(then_part)
            SKIP_ELSE = False
        else:
            SKIP_ELSE = True
        return None

    if stmt.startswith("else "):
        else_part = stmt[5:].strip().rstrip(';').strip()
        if SKIP_ELSE:
            exec_s(else_part)
            SKIP_ELSE = False
        return None

    # === while ===
    if stmt.startswith("while"):
        start = stmt.find('(')
        end   = stmt.find(')', start)
        if start == -1 or end == -1:
            print("ERROR: while missing parentheses")
            return None
        cond_str = stmt[start+1:end].strip()
        body     = stmt[end+1:].strip().rstrip(';').strip()
        while eval_e(cond_str) == 1:
            if body in BLOCKS: exec_b(BLOCKS[body])
            else:              exec_s(body)
            if SKIP_LOOP: SKIP_LOOP = False; break
            if RETURNING: break
        return None

    # === for ===
    if stmt.startswith("for "):
        m = re.match(r'^for\s*\(\s*(\w+)\s+in\s+(.+?)\s*\)\s*(.+)$', stmt)
        if m:
            varname       = m.group(1)
            iterable_expr = m.group(2).strip()
            body          = m.group(3).strip().rstrip(';').strip()
            iterable      = eval_e(iterable_expr)
            if isinstance(iterable, (list, range)):
                for value in iterable:
                    if varname in LOCALS: LOCALS[varname] = value
                    else:                 VARS[varname]   = value
                    if body in BLOCKS: exec_b(BLOCKS[body])
                    else:              exec_s(body)
                    if SKIP_LOOP: SKIP_LOOP = False; break
                    if RETURNING: break
            else:
                print("ERROR: for loop expected list or range")
        else:
            print("ERROR: Invalid for syntax")
        return None

    # === bare CODE block ===
    if stmt in BLOCKS and "CODE" in stmt:
        return exec_b(BLOCKS[stmt])

    # === log with name ===
    if re.fullmatch(r"^log [a-zA-Z_]\w*$", stmt):
        name = stmt[4:].strip()
        val  = eval_e(name)
        if val is not None: print(f"{name}: {val}")
        else: raise_error(1)
        return None

    # === logval expr ===
    if stmt.startswith("logval "):
        value = eval_e(stmt[7:].strip())
        print(value, end=VARS.get("____LOGVALEND", '\n'))
        return None

    # =====================================================================
    #  ASSIGNMENTS  — all handled via parse_chain + compound/set helpers
    # =====================================================================

    # local declaration  (must come before generic = check)
    m = re.match(r'^local\s+([a-zA-Z_]\w*)\s*=\s*(.+)$', stmt)
    if m:
        name        = m.group(1)
        LOCALS[name] = eval_e(m.group(2))
        if DEBUG: print(f"local '{name}' = {LOCALS[name]}")
        return None

    # var declaration  (must come before generic = check)
    m = re.match(r'^var\s+([a-zA-Z_]\w*)\s*=\s*(.+)$', stmt)
    if m:
        name = m.group(1)
        val  = eval_e(m.group(2))
        if LOCALS: LOCALS[name] = val
        else:      VARS[name]   = val
        if DEBUG: print(f"var '{name}' = {val}")
        return None

    # compound assignments: +=  -=  *=  /=  %=  ^=
    comp_m = re.match(r'^(.+?)\s*(\+=|-=|\*=|/=|%=|\^=)\s*(.+)$', stmt)
    if comp_m:
        lhs_str = comp_m.group(1).strip()
        op      = comp_m.group(2)
        rhs_str = comp_m.group(3).strip()
        parsed  = parse_chain(lhs_str)
        if parsed:
            base, steps = parsed
            rval        = eval_e(rhs_str)
            chain_compound(base, steps, op, rval)
            return None

    # plain / chained assignment  (lhs = rhs)
    # We split on the FIRST bare = that isn't part of ==, !=, <=, >=
    eq_m = re.match(r'^(.+?)\s*(?<![=!<>])=(?!=)\s*(.+)$', stmt)
    if eq_m:
        lhs_str = eq_m.group(1).strip()
        rhs_str = eq_m.group(2).strip()
        parsed  = parse_chain(lhs_str)
        if parsed:
            base, steps = parsed
            val         = eval_e(rhs_str)
            chain_set(base, steps, val)
            return None
        # fallback: treat lhs as plain identifier
        if re.fullmatch(r'[a-zA-Z_]\w*', lhs_str):
            val = eval_e(rhs_str)
            if lhs_str in LOCALS: LOCALS[lhs_str] = val
            elif lhs_str in VARS: VARS[lhs_str]   = val
            else:
                raise_error(1)
            return None

    # === hazard / traperr / finally ===
    m = re.match(
        r'^hazard\s+(____(?:CODE|LIST|OBJ)_\w+__)\s+traperr\s*\(([^)]+)\)\s*(____(?:CODE|LIST|OBJ)_\w+__)'
        r'(?:\s+finally\s+(____(?:CODE|LIST|OBJ)_\w+__))?$',
        stmt
    )
    if m:
        hazard_block  = BLOCKS[m.group(1)]
        trap_expr     = m.group(2).strip()
        traperr_block = BLOCKS[m.group(3)]
        finally_block = BLOCKS[m.group(4)] if m.group(4) else None

        trap_val  = eval_e(trap_expr)   # list, range, or single int
        triggered = False

        # run hazard block statement by statement
        stmts = [s.strip() for s in hazard_block.split(';') if s.strip()]
        for s in stmts:
            exec_s(s)
            if ERROR_ID != 0:
                eid = ERROR_ID
                # check if this error is in the trap list
                if isinstance(trap_val, (list, range)):
                    matched = eid in trap_val
                else:
                    matched = eid == int(trap_val)
                if matched:
                    ERROR_ID = 0
                    VARS['____TRAPPED'] = eid
                    exec_b(traperr_block)
                    triggered = True
                # whether matched or not, stop executing hazard block
                break

        # finally always runs — save/restore ERROR_ID so exec_b doesn't misfire on a pending uncaught error
        if finally_block:
            saved_err = ERROR_ID
            ERROR_ID  = 0
            exec_b(finally_block)
            if ERROR_ID == 0:   # finally didn't raise a new error
                ERROR_ID = saved_err

        return None

    # === fallback: evaluate as expression (function call, etc.) ===
    return eval_e(stmt)


# =============================================================
#  RUN
# =============================================================
def _run_isolated(program):
    """Run program in a clean sandbox, saving and restoring all global state.
    Returns the module's VARS (excluding ____builtins)."""
    global VARS, BLOCKS, block_counter, SKIP_ELSE, SKIP_LOOP
    global LOCALS, RETURN_VALUE, RETURNING, ERROR_ID
    global FILES, FILE_HANDLE_COUNTER
    global CURRENT_STMT, CURRENT_STMT_NUM

    # save caller state
    saved = dict(
        VARS            = VARS.copy(),
        BLOCKS          = BLOCKS.copy(),
        block_counter   = block_counter,
        SKIP_ELSE       = SKIP_ELSE,
        SKIP_LOOP       = SKIP_LOOP,
        LOCALS          = LOCALS.copy(),
        RETURN_VALUE    = RETURN_VALUE,
        RETURNING       = RETURNING,
        ERROR_ID        = ERROR_ID,
        FILES           = FILES.copy(),
        FILE_HANDLE_COUNTER = FILE_HANDLE_COUNTER,
        CURRENT_STMT     = CURRENT_STMT,
        CURRENT_STMT_NUM = CURRENT_STMT_NUM,
    )

    # fresh state
    VARS                = {}
    VARS["____LOGVALEND"] = '\n'
    VARS["true"]        = True;  VARS["false"] = False
    VARS["nil"]         = None
    BLOCKS              = {}
    block_counter       = 0
    SKIP_ELSE           = False; SKIP_LOOP    = False
    LOCALS              = {}
    RETURN_VALUE        = None
    RETURNING           = False
    ERROR_ID            = 0
    FILES               = {}
    FILE_HANDLE_COUNTER = 0

    CURRENT_STMT_NUM = 0
    CURRENT_STMT     = ""

    prg_nsp   = preprocess(program)
    stmt_list = [s.strip() for s in prg_nsp.split(';') if s.strip()]
    for stmt in stmt_list:
        CURRENT_STMT_NUM += 1
        CURRENT_STMT      = stmt
        exec_s(stmt)
        if ERROR_ID != 0:
            format_error()
            break

    result        = VARS.copy()
    module_blocks = BLOCKS.copy()

    # stamp every function with a closure (snapshot of module vars)
    # so sibling vars like pi, tau, e are in scope when called externally
    closure = {k: v for k, v in result.items() if not k.startswith("____")}
    for v in result.values():
        if isinstance(v, dict) and "params" in v:
            v["closure"] = closure

    # restore caller state
    VARS                = saved["VARS"]
    BLOCKS              = saved["BLOCKS"]
    BLOCKS.update(module_blocks)    # merge so module functions can still find their bodies
    block_counter       = saved["block_counter"]
    SKIP_ELSE           = saved["SKIP_ELSE"]
    SKIP_LOOP           = saved["SKIP_LOOP"]
    LOCALS              = saved["LOCALS"]
    RETURN_VALUE        = saved["RETURN_VALUE"]
    RETURNING           = saved["RETURNING"]
    ERROR_ID            = saved["ERROR_ID"]
    FILES               = saved["FILES"]
    FILE_HANDLE_COUNTER = saved["FILE_HANDLE_COUNTER"]
    CURRENT_STMT        = saved["CURRENT_STMT"]
    CURRENT_STMT_NUM    = saved["CURRENT_STMT_NUM"]

    return result


def run_program(program):
    global GLOBALS
    result = _run_isolated(program)
    GLOBALS.update(result)
    return result


run_program(program)
