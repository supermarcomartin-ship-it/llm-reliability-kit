# Quick start · EN / ไทย / 한국어 / 日本語 / 中文
Offline demo, Python 3.10+; no API key.

```sh
python -m reliability_kit gui --work-dir runs/gui
```

**English:** Select a template, preview the contract, then Run offline. Queue demo intentionally blocks the owner-approval gate and skips its dependent installation, while three independent tasks pass. Resume verifies identical accepted artifacts without new calls.

**ไทย:** เลือกเทมเพลต ดูสัญญางาน แล้วกด Run offline งานที่ต้องการสิทธิ์เจ้าของจะอยู่ BLOCKED และข้ามงานต่อเนื่อง แต่ 3 งานที่เป็นอิสระยังผ่านได้ กด Resume เพื่อตรวจและคืนผลเดิมโดยไม่เรียกโมเดลใหม่

**한국어:** 템플릿을 선택하고 작업 계약을 확인한 뒤 Run offline을 누릅니다. 권한이 필요한 작업은 BLOCKED, 해당 작업에 의존하는 항목은 SKIPPED_DEP가 되며 독립 작업 3개는 계속 실행됩니다. Resume은 새 모델 호출 없이 승인된 결과를 다시 검증합니다.

**日本語:** テンプレートを選び、契約内容を確認して Run offline を押します。権限が必要なタスクは BLOCKED、依存タスクは SKIPPED_DEP となりますが、独立した3つのタスクは継続します。Resume は新たなモデル呼び出しなしで承認済み成果物を再検証します。

**中文（简体）：** 选择模板，预览任务约定，再点击 Run offline。需要所有者权限的任务将标记为 BLOCKED，其依赖项为 SKIPPED_DEP，但三个独立任务仍会继续执行。Resume 在不重新调用模型的情况下验证已接受的成果。

Windows may use `py -3`; macOS may use `python3`. This package is a private offline candidate, not a verified native installer.
