# QEraser

<p align="center">
  <strong>基于工业级安全标准的跨平台数据深度擦除与隐私粉碎工具</strong><br>
  <sub>涵盖 1~35 轮覆写算法、NTFS 元数据销毁、多轮文件名混淆与灵动悬浮窗交互</sub>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-blue?style=flat-square" alt="Platform" />
  <img src="https://img.shields.io/badge/Python-3.9%2B-informational?style=flat-square" alt="Python" />
  <img src="https://img.shields.io/badge/CLI%20%26%20GUI-Supported-brightgreen?style=flat-square" alt="CLI & GUI" />
  <img src="https://img.shields.io/badge/License-GPL--3.0-orange?style=flat-square" alt="License" />
</p>

---

## 📌 项目概述

**QEraser** 是一款集**工业级数据销毁算法**、**极速终端命令行 (CLI)** 与 **现代桌面图形交互 (GUI)** 于一体的隐私清理工具。支持在终端极速粉碎文件，也支持在桌面唤出布偶猫悬浮窗进行拖拽交互。

---

## 🚀 快速上手

### 1. 终端命令行模式 (CLI)

```bash
# 默认使用美军标 3-Pass 擦除文件
qeraser secret.docx passwords.txt

# 静默擦除整个目录（跳过确认提示）
qeraser -y ./target_folder

# 使用 Peter Gutmann 35-Pass 极限算法销毁数据
qeraser -s gutmann confidential.db
```

### 2. 桌面图形界面模式 (GUI)

```bash
# 启动图形控制中心与桌面布偶猫悬浮窗
qeraser --gui

# 或在终端直接输入 qeraser 不带任何参数
qeraser
```

---

## 🛡️ 核心擦除算法支持

| 算法标识 (`-s`) | 擦除标准 | 覆写轮数 | 适用场景 |
| :--- | :--- | :---: | :--- |
| `1pass` | 快速伪随机覆写 | 1-Pass | 日常快速清理大文件 |
| `dod` | 美军标 DoD 5220.22-M | 3-Pass | 个人隐私、敏感文档销毁（默认） |
| `dod-ece` | 美军标 DoD 5220.22-M (ECE) | 7-Pass | 高价值商业文档与账目 |
| `bsi` | 德国 BSI / VSITR 标 | 7-Pass | 政府与高合规要求场景 |
| `gutmann` | Peter Gutmann 算法 | 35-Pass | 涉密级终极数据粉碎 |

---

## 📄 开源许可

本项目基于 [GNU General Public License v3.0 (GPL-3.0)](LICENSE) 协议开源。\n