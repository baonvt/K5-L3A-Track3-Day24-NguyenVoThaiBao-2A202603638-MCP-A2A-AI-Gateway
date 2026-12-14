# Báo cáo Day 24 · Track 3 · Nguyễn Võ Thái Bảo · 2A202603638

Fork: https://github.com/baonvt/K5-L3A-Track3-Day24-NguyenVoThaiBao-2A202603638-MCP-A2A-AI-Gateway

## 0. Dự đoán trước thí nghiệm

Bản dự đoán này được commit trước mọi lần chạy có note `fault=...`.
Commit dự đoán sẽ được ghi bằng mã commit sau khi tạo commit.

| Điều kiện | Dự đoán retries | Dự đoán fallback_cases | Vì sao |
|---|---:|---:|---|
| fault=0 | 0 | 0 | Không tiêm lỗi; đơn không tồn tại là kết luận nghiệp vụ, không phải lỗi gateway. |
| fault=0.05 | 20–50 | 0–1 | Với khoảng 500–700 lời gọi, retry che phần lớn lỗi; xác suất hỏng cả ba lần là 0.05³. |
| fault=0.2 | 100–200 | 2–8 | Retry tăng; xác suất hỏng cả ba lần là 0.2³ và mỗi case cần nhiều nguồn. |

Dự đoán giả định lỗi độc lập, tối đa ba attempts, một lần chạy mỗi điều kiện; không diễn giải thành bảo đảm thống kê.

## 1. Thí nghiệm độ bền

Chưa chạy: sẽ bổ sung số đo thực tế từ results/runs.csv sau khi hoàn thành workflow.

## 2. Naive so với resilient

Sẽ ghi kết quả thực thi day24 simulate.

## 3. Phân tích ba case

Sẽ dẫn output và evidence_ref do MCP cấp ở lần chạy cuối.

## 4. Giới hạn

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Olist 2016–2018 cộng tình huống tiêm thêm | Refund và lỗi thanh toán không chứng minh tần suất lỗi trong vận hành thật. |
| Khiếu nại theo mẫu tiếng Anh | Phân loại bằng từ khóa chưa được kiểm chứng với hội thoại tự nhiên hoặc tiếng Việt. |
| Gateway local, lỗi ngẫu nhiên | Chưa đo outage kéo dài, mất mạng, tải đồng thời hoặc độ trễ dịch vụ thật. |
| Scorer theo đáp án | Schema/provenance PASS không đồng nghĩa độ chính xác nghiệp vụ 100%; không có scorer đáp án riêng để xác nhận. |

## 5. Ghi nhận hỗ trợ

Dùng OpenAI Codex để triển khai workflow, chạy lệnh kiểm tra, thí nghiệm và soạn tài liệu từ số đo thật. Tài liệu: README.md, docs/GUIDE.md, docs/mock-server.md, docs/resilience.md, SUBMISSION.md và các schema công khai. Không dùng LLM trong runtime của solve_case. Không đọc RULES.md theo yêu cầu người dùng.

## 6. Bonus

Không triển khai hai bài nâng cao tùy chọn; hoàn thành luồng lab chính.
