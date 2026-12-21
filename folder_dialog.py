#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Native Windows folder picker helper for 照片地图.

Runs as a short-lived separate process so the Tk dialog always owns its own
main thread. Prints the chosen absolute path as UTF-8 on stdout, or nothing
when the user cancels. The caller (photo_map.py) validates the result.
"""

from __future__ import annotations

import argparse
import os
import sys


def _starting_directory(initial):
    """Start at a sensible existing directory near the user's hint."""
    candidates = []
    if initial:
        raw = str(initial).strip().strip('"').strip("'")
        if raw and len(raw) <= 4096:
            expanded = os.path.expandvars(os.path.expanduser(raw))
            candidates.append(expanded)
            if os.path.isfile(expanded):
                candidates.append(os.path.dirname(expanded))
    profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    candidates.extend([
        os.path.join(profile, "Pictures"),
        os.path.join(profile, "Desktop"),
        profile,
    ])
    for candidate in candidates:
        try:
            path = os.path.abspath(candidate)
        except (OSError, ValueError):
            continue
        # Walk upward from a stale or non-existing hint to its nearest parent.
        while path and not os.path.isdir(path):
            parent = os.path.dirname(path)
            if parent == path:
                break
            path = parent
        if path and os.path.isdir(path):
            return path
    return None


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="选择照片文件夹")
    parser.add_argument("--initial", default=None, help="初始定位的文件夹")
    parser.add_argument("--title", default="选择照片文件夹 · 照片地图")
    args = parser.parse_args(argv)

    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        print("当前 Python 缺少 Tk 图形界面组件：%s" % exc, file=sys.stderr)
        return 3

    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.title("照片地图")
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        root.update_idletasks()
        options = {"parent": root, "title": args.title, "mustexist": True}
        start = _starting_directory(args.initial)
        if start:
            options["initialdir"] = start
        selected = filedialog.askdirectory(**options)
    except Exception as exc:
        print("无法显示文件夹选择窗口：%s" % exc, file=sys.stderr)
        return 4
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass

    if selected:
        path = os.path.normpath(os.path.abspath(selected))
        print(path, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
