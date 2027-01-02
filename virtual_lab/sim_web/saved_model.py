"""Read fitted numeric data from desktop .syspy files without executing pickle code."""

import base64
from dataclasses import dataclass
from math import comb, prod
import pickletools

import numpy as np


@dataclass(eq=False)
class _Symbol:
    module: str
    name: str


@dataclass(eq=False)
class _Object:
    symbol: _Symbol
    args: tuple
    state: object = None


def _read_data(payload):
    """Parse the data subset of protocols 4/5. Globals and calls stay inert."""
    stack, marks, memo = [], [], []
    for index, (op, arg, _) in enumerate(pickletools.genops(payload)):
        if index > 250_000:
            raise ValueError("Too many records")
        code = op.name
        if code in ("PROTO", "FRAME"):
            continue
        if code == "STOP" and len(stack) == 1 and not marks:
            return stack[0]
        if code == "MARK":
            marks.append(len(stack))
        elif code in ("SHORT_BINUNICODE", "BINUNICODE", "BININT", "BININT1", "BININT2", "BINFLOAT",
                      "LONG1", "SHORT_BINBYTES", "BINBYTES", "BYTEARRAY8", "NONE"):
            stack.append(arg)
        elif code in ("NEWTRUE", "NEWFALSE"):
            stack.append(code == "NEWTRUE")
        elif code in ("EMPTY_LIST", "EMPTY_DICT", "EMPTY_TUPLE"):
            stack.append({"EMPTY_LIST": [], "EMPTY_DICT": {}, "EMPTY_TUPLE": ()}[code])
        elif code == "MEMOIZE":
            memo.append(stack[-1])
        elif code in ("BINGET", "LONG_BINGET"):
            stack.append(memo[arg])
        elif code == "STACK_GLOBAL":
            name, module = stack.pop(), stack.pop()
            if not isinstance(module, str) or not isinstance(name, str):
                raise ValueError
            stack.append(_Symbol(module, name))
        elif code in ("REDUCE", "NEWOBJ"):
            args, symbol = stack.pop(), stack.pop()
            if not isinstance(symbol, _Symbol) or not isinstance(args, tuple):
                raise ValueError
            stack.append(_Object(symbol, args))
        elif code == "BUILD":
            state = stack.pop()
            stack[-1].state = state
        elif code == "APPEND":
            value = stack.pop()
            stack[-1].append(value)
        elif code in ("SETITEM", "SETITEMS", "APPENDS", "TUPLE", "TUPLE1", "TUPLE2", "TUPLE3"):
            start = (len(stack) - 2 if code == "SETITEM" else
                     len(stack) - int(code[-1]) if code[-1].isdigit() else marks.pop())
            values = stack[start:]
            del stack[start:]
            if code.startswith("TUPLE"):
                stack.append(tuple(values))
            elif code == "APPENDS":
                stack[-1].extend(values)
            else:
                stack[-1].update(zip(values[::2], values[1::2], strict=True))
        else:
            raise ValueError("Unsupported data encoding")
    raise ValueError("Incomplete file")


def _numeric(obj):
    if isinstance(obj, (float, int)):
        return obj
    if not obj.symbol.module.startswith("numpy"):
        raise ValueError
    if obj.symbol.name == "_reconstruct":
        _, shape, dtype, fortran, data = obj.state
    elif obj.symbol.name == "_frombuffer":
        data, dtype, shape, order = obj.args
        fortran = order == "F"
    elif obj.symbol.name == "scalar":
        dtype, data = obj.args
        shape, fortran = (), False
    else:
        raise ValueError
    kind = dtype.args[0]
    if kind not in ("i4", "i8", "u4", "u8", "f4", "f8") or not isinstance(data, (bytes, bytearray)):
        raise ValueError
    if len(shape) > 2 or any(not isinstance(d, int) or d < 0 for d in shape) or prod(shape) > 100_000:
        raise ValueError
    array = np.frombuffer(data, dtype=np.dtype(kind).newbyteorder(dtype.state[1]))
    if not np.isfinite(array).all():
        raise ValueError
    return array.reshape(shape, order="F" if fortran else "C").copy() if shape else array.item()


def _restore(root):
    from sysidentpy import basis_function
    from sysidentpy.model_structure_selection import FROLS
    from pydaq.utils.identification import BASES

    fields = root.state
    if not root.symbol.module.startswith("sysidentpy.") or fields["model_type"] != "NARMAX":
        raise ValueError
    basis = fields["basis_function"]
    name = basis.symbol.name
    options = basis.state
    degree = int(_numeric(options["degree"]))
    lag = int(_numeric(fields["max_lag"]))
    if not 1 <= degree <= 10 or not 1 <= lag <= 999:
        raise ValueError
    lags = {}
    for key in ("xlag", "ylag"):
        value = fields[key]
        values = value if isinstance(value, list) else [value]
        if not values or any(type(v) is not int or not 1 <= v <= lag for v in values):
            raise ValueError
        lags[key] = value
    count = sum(len(v) if isinstance(v, list) else v for v in lags.values())
    if comb(count + degree, degree) > 1_000_000:
        raise ValueError
    args = {key: bool(options[key]) for key in ("include_bias", "ensemble") if key in options}
    if name == "ScaledBernstein":
        from pydaq.utils.bernstein import ScaledBernstein
        lower, span = _numeric(options["lower"]), _numeric(options["span"])
        basis_fn = ScaledBernstein(degree, command=[lower[1], lower[1] + span[1]],
                                   response=[lower[0], lower[0] + span[0]], **args)
    elif name in BASES.values():
        if name == "Fourier":
            args.update(n=int(_numeric(options["n"])), p=float(_numeric(options["p"])))
            if not 1 <= args["n"] <= 100 or not args["p"] > 0:
                raise ValueError
        basis_fn = getattr(basis_function, name)(degree=degree, **args)
    else:
        raise ValueError
    # Build a fresh predictor. No uploaded instance, estimator or callback is executed.
    model = FROLS(**lags, basis_function=basis_fn)
    model.n_inputs, model.max_lag = 1, lag
    model.final_model = _numeric(fields["final_model"])
    model.theta = _numeric(fields["theta"]).reshape(-1, 1)
    model.n_terms = len(model.theta)
    if model.final_model.ndim != 2 or len(model.final_model) != model.n_terms or not 0 < model.n_terms <= 4096:
        raise ValueError
    if model.final_model.dtype.kind not in "iu" or model.final_model.max() > 2999 or model.final_model.min() < 0:
        raise ValueError
    model.pivv = _numeric(fields["pivv"])
    model.err = _numeric(fields["err"]) if fields.get("err") is not None else np.zeros(model.n_terms)
    return model


def read_saved_model(encoded):
    try:
        if len(encoded) > 12_000_000:
            raise ValueError
        return _restore(_read_data(base64.b64decode(encoded, validate=True)))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("Invalid or unsupported fitted .syspy model.") from exc
