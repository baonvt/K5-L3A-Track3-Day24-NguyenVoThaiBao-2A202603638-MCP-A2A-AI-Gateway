# Chạy lại lab trên Windows

Chạy từ thư mục gốc repo, Python 3.11 trở lên. Máy thực hiện bài này dùng Python 3.12.10.
Đặt encoding UTF-8 để lệnh verify in được thông báo tiếng Việt trong PowerShell:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
```

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
Copy-Item .env.example .env
```

Điền MCP_API_KEY vào `.env`, dạng `sk-team-2A202603638_<random>`; không commit key.
Tải dữ liệu bằng `scripts/download_data.ps1` theo README. Dữ liệu không nằm trong Git.

Nếu Windows Application Control chặn `day24.exe`, dùng module Python tương đương:

```powershell
.\.venv\Scripts\python.exe -m student_agent.cli build-world
.\.venv\Scripts\python.exe -m student_agent.cli validate-inputs
.\.venv\Scripts\python.exe -m pytest -q tests checks
.\.venv\Scripts\python.exe -m ruff check src/student_agent/workflow.py checks
```

Terminal 1:

```powershell
.\.venv\Scripts\python.exe -m student_agent.cli mock-server
```

Terminal 2:

```powershell
.\.venv\Scripts\python.exe -m student_agent.cli mcp-tools
.\.venv\Scripts\python.exe -m student_agent.cli run --note dev
.\.venv\Scripts\python.exe -m student_agent.cli validate
.\.venv\Scripts\python.exe -m student_agent.cli simulate
```

Commit dự đoán trước thí nghiệm. Với mỗi F bằng 0, 0.05, 0.2, dừng server cũ,
chạy lại với `mock-server --fault-rate F`, rồi `run --note "fault=F"`.
Số đo ngẫu nhiên giữa các lần chạy có thể khác nhau.

Cuối cùng khởi động lại server `mock-server` không tiêm lỗi, rồi:

```powershell
.\.venv\Scripts\python.exe -m student_agent.cli run --note final
.\.venv\Scripts\python.exe -m student_agent.cli package
.\.venv\Scripts\python.exe -m student_agent.cli verify --mssv 2A202603638
```

Không xóa audit trước khi package. Mỗi server restart tạo run_id mới;
chỉ bản ZIP sau lần chạy `final` được dùng để nộp. Người học tự nộp link fork lên LMS.
