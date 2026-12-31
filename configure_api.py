import getpass
import json
import os
import tempfile
from pathlib import Path

import httpx

from backend.tools.connectors import cloud, config, providers


def main():
    print("知页 · 本机 API 设置（仅管理员可选择外部模型）")
    name = input("输入 openai 或 deepseek：").strip().lower()
    if name not in providers:
        return
    _url, key, model = providers[name]
    path = Path("data/private/providers.json")
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    v = config()
    op = input("1 保存配置　2 测试连接　3 移除本地配置：").strip()
    if op == "2":
        if input("将发送一条测试消息，可能产生 API 费用。输入 YES 继续：") != "YES":
            return
        try:
            reply = cloud(name, "Reply OK", {"calls": 0, "limit": 6000, "used": 0})
            print("已连接" if reply else "收到空回复，请检查模型与输出预算")
        except (ValueError, KeyError, IndexError, TypeError, httpx.HTTPError) as e:
            print(
                "连接失败，请检查模型、密钥、网络和余额",
                type(e).__name__,
                getattr(getattr(e, "response", None), "status_code", ""),
            )
        return
    if op == "1":
        m = input("模型 ID（按账号实际可用型号填写）：").strip()
        k = getpass.getpass("API Key（输入不可见）：").strip()
        if not k or not m:
            return
        v.update({key: k, model: m})
    elif op == "3":
        v.pop(key, None)
        v.pop(model, None)
    else:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(v, f)
    os.replace(f.name, path)
    print("本地配置已更新。刷新知页即可。环境变量优先。")


if __name__ == "__main__":
    main()
