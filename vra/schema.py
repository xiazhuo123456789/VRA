"""轻量 schema 校验与 JSON 读写。不引第三方依赖，产物落盘前必须过校验。"""

import json
import os
import tempfile


def require(d, fields, where):
    """d 必须是 dict 且含 fields 中的键；fields 值为类型或 None（只查存在）。"""
    from .errors import err
    if not isinstance(d, dict):
        raise err("SCHEMA_INVALID", "%s 应为对象" % where)
    for k, t in fields.items():
        if k not in d:
            raise err("SCHEMA_INVALID", "%s 缺字段 %s" % (where, k))
        if t is not None and not isinstance(d[k], t):
            raise err("SCHEMA_INVALID", "%s.%s 类型应为 %s" % (where, k, t.__name__))
    return d


def write_json(path, data):
    """原子写：先写临时文件再替换，避免半截 JSON。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path):
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(text)