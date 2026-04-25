from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def run(cmd: list[str]) -> None:
    print(f"\n> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=ROOT, check=True)


def ensure_env() -> None:
    env_path = ROOT / ".env"
    if env_path.exists():
        return
    template = ROOT / ".env.example"
    env_path.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    print("已创建 .env，请按需补充真实模型配置。")


def seed_data() -> None:
    seed_cmd = ["docker", "compose", "exec", "-T", "backend", "python", "/app/db/seed_data.py"]
    for attempt in range(1, 11):
        try:
            print(f"\n尝试写入种子数据，第 {attempt}/10 次")
            subprocess.run(seed_cmd, cwd=ROOT, check=True)
            return
        except subprocess.CalledProcessError:
            if attempt == 10:
                raise
            time.sleep(3)


def main() -> int:
    if shutil.which("docker") is None:
        print("未检测到 docker，请先安装并启动 Docker Desktop。")
        return 1

    ensure_env()

    run(["docker", "build", "-t", "text2sql_sandbox:latest", "./sandbox_image"])
    run(["docker", "compose", "up", "--build", "-d"])
    seed_data()

    print("\nAgent 项目已启动：")
    print("Frontend: http://127.0.0.1:4173")
    print("Backend:  http://127.0.0.1:8000")
    print("Docs:     http://127.0.0.1:8000/docs")
    print("\n提示：如果需要真实分析结果，请补充 .env 里的模型配置。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"\n启动失败，命令退出码：{exc.returncode}")
        raise SystemExit(exc.returncode)
