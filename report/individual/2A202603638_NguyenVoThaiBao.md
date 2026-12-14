# Báo cáo Day 24 · Track 3 · Nguyễn Võ Thái Bảo · 2A202603638

Fork: https://github.com/baonvt/K5-L3A-Track3-Day24-NguyenVoThaiBao-2A202603638-MCP-A2A-AI-Gateway

## 0. Dự đoán trước thí nghiệm

Commit dự đoán: `62dfef8` (Du doan thi nghiem do ben Day 24). Commit được tạo trước mọi lần chạy fault=...; có thể đối chiếu nội dung dự đoán bằng git show 62dfef8.

| Điều kiện | Dự đoán retries | Dự đoán fallback_cases | Vì sao |
|---|---:|---:|---|
| fault=0 | 0 | 0 | Không tiêm lỗi; đơn không tồn tại là kết luận nghiệp vụ. |
| fault=0.05 | 20–50 | 0–1 | Ước khoảng 500–700 lời gọi; xác suất hỏng cả ba lần là 0.05³. |
| fault=0.2 | 100–200 | 2–8 | Retry tăng; xác suất hỏng cả ba lần là 0.2³ và một case cần nhiều nguồn. |

Đối chiếu: quan sát lần lượt 0/21/104 retries và 0/0/5 fallback; đều trong khoảng dự đoán. Ước lượng số lời gọi nền cao hơn thực tế: workflow chỉ cần 390 calls khi không lỗi vì chọn tool theo miền và dừng sớm ở đơn không tồn tại. Dự đoán giả định lỗi độc lập, tối đa ba attempts; một lần chạy mỗi điều kiện không đủ để ước lượng độ tin cậy thống kê.

## 1. Thí nghiệm độ bền

Chạy ngày 14/12/2026 (giờ Việt Nam). Mỗi điều kiện khởi động một mock-server mới, fault-rate 0, 0.05, 0.2, không thêm latency, gateway giữ max_attempts=3 và call_timeout=60 giây. Case tuần tự, không dùng LLM. Số liệu dưới đây lấy nguyên từ results/runs.csv.

| note | workflow_sha | requests | server_calls | retries | failures | fallback_cases |
|---|---|---|---|---|---|---|
| fault=0 | f7fd091561f5 | 390 | 390 | 0 | 0 | 0 |
| fault=0.05 | f7fd091561f5 | 390 | 411 | 21 | 0 | 0 |
| fault=0.2 | f7fd091561f5 | 380 | 484 | 104 | 5 | 5 |
| final | f7fd091561f5 | 390 | 390 | 0 | 0 | 0 |

Ở fault=0.05, 21 retry giải quyết lỗi tạm thời, failures=0 và fallback_cases=0. Ở fault=0.2, 104 retry vẫn còn 5 failures transient sau ba attempts, tương ứng 5 case fallback (5% bộ case); không thể kết luận retry che mọi lỗi ở mức này.

Server_calls lớn hơn requests 21 ở fault=0.05 và 104 ở fault=0.2, đúng số retries. Requests giảm từ 390 xuống 380 ở fault=0.2 vì case dừng sớm khi một tool hết retry. Cache_hits=0 trong workflow vì không cố ý gọi lặp; tác dụng idempotency được đo riêng trong simulate.

Các case fallback ở fault=0.2:

| Case | Tool hết retry | Hệ quả |
|---|---|---|
| L3A_MOCK_008 | get_order | Chưa xác nhận đơn, không kết luận thu thừa |
| L3A_MOCK_053 | get_order | Chưa xác nhận đơn, không kết luận giao trễ |
| L3A_MOCK_063 | get_policy | Thiếu policy, không tự bồi hoàn |
| L3A_MOCK_067 | get_refunds | Không biết trạng thái refund |
| L3A_MOCK_087 | get_order_items | Chưa so được giá hàng với thanh toán |

Cả năm case được CLI hạ xuống insufficient_evidence / needs_investigation, confidence 0.2, hoàn 0 và không tạo ref giả. Đây là fallback kỹ thuật, khác 9 case ORDER_NOT_FOUND có ref found=false thật. Lần final khởi động lại server không lỗi, requests=server_calls=390, retries=failures=fallback_cases=0. Bài đóng gói dùng outputs/traces của final.

## 2. Naive so với resilient (day24 simulate)

Số calls là lời gọi server trong mô phỏng, retry là số lần gọi lại; dedup gồm cache hits và inflight joins.

| Scenario | Naive | Calls naive | Resilient | Calls resilient | Retry | Dedup | LLM |
|---|---|---:|---|---:|---:|---:|---|
| happy_path | OK | 4 | OK | 4 | 0 | 0 | — |
| transient_timeout | CRASH | 2 | OK | 3 | 1 | 0 | — |
| server_503_twice | CRASH | 1 | OK | 4 | 2 | 0 | — |
| hung_call | OK | 2 | OK | 3 | 1 | 0 | — |
| full_outage | CRASH | 2 | FALLBACK | 4 | 2 | 0 | — |
| not_found | CRASH | 1 | FALLBACK | 1 | 0 | 0 | — |
| bad_response | CRASH | 2 | FALLBACK | 2 | 0 | 0 | — |
| duplicate_calls | OK | 5 | OK | 2 | 0 | 3 | — |
| llm_primary_down | CRASH | 1 | OK | 1 | 0 | 0 | secondary |
| llm_bad_json | CRASH | 1 | OK | 1 | 0 | 0 | secondary |
| llm_all_down | CRASH | 1 | FALLBACK | 1 | 0 | 0 | rule_fallback |

Ở server_503_twice, naive crash ngay call đầu; resilient có 2 retry và hoàn thành sau 4 server calls tổng cộng. Ở duplicate_calls, cache/gộp request đang chạy theo idempotency key giảm calls từ 5 xuống 2, dedup=3. Full_outage vẫn cần fallback hữu hạn, không retry vô tận. Hung_call ở naive vẫn OK vì mô phỏng không áp timeout; resilient giới hạn timeout nên retry một lần. Gateway LLM chỉ được kiểm trong mô phỏng, không dùng trong solve_case.

## 3. Phân tích ba case từ lần final

### 3.1 Thiếu evidence: L3A_MOCK_007

Lời khách: "I paid for order 17730abfa8d9d28e57620c6e99043790 and never heard back. What happened?"

Kết luận `insufficient_evidence`, `needs_investigation`, confidence 0.2; hoàn 0.00 BRL.

| Agent | Tool | evidence_ref ở lần final |
|---|---|---|
| order-agent | get_order | `ev_MOCK_TiZ3V1d27c15Ajmj5a8mZaxUbBksox4j` |

Order agent nhận found=false; không dùng lời khách làm bằng chứng thanh toán. Verifier xác nhận hoàn 0, confidence thấp và trích ref vắng mặt. Không gọi tiếp payment/seller với ID suy đoán.

### 3.2 Xung đột nguồn: L3A_MOCK_021

Lời khách: "Order be8e82214fcaada34c6b645f54e20737 arrived 22 days late. I want compensation."

Kết luận `late_delivery_logistics`, `action_required`, confidence 0.95; hoàn 14.10 BRL.

| Agent | Tool | evidence_ref ở lần final |
|---|---|---|
| order-agent | get_order | `ev_MOCK_1WHDtjpw7CbLGUP0uZfapenr4j4euAL_` |
| order-agent | get_order_items | `ev_MOCK_FYRRo5ouDb-Qv2hu70CIxtY251mMKYy3` |
| shipment-agent | get_shipment | `ev_MOCK_N9AkpIO2WN4Mi6dDIM8jiNMvK-2p2TNA` |
| policy-agent | get_policy | `ev_MOCK_MSSzLNM6QVIAvap9W2Bg479BVfhomWtY` |
| policy-agent | get_policy | `ev_MOCK_26fFupQoiMLJdNNXBx3H-cmCjCDIkgor` |

Order và shipment khác delivered_at. Policy agent lấy data_sources, chọn shipment làm nguồn có thẩm quyền; output ghi field delivered_at, sources order/shipment và SHIPMENT_AUTHORITATIVE. Shipment agent xác nhận giao trễ nhưng bàn giao đúng hạn nên bên chịu trách nhiệm là logistics_provider. Confidence giảm từ 0.98 xuống 0.95 vì có xung đột nguồn.

### 3.3 Chưa chắc về phân bổ trách nhiệm: L3A_MOCK_022

Lời khách: "Order e6b23db78d4473c921fb9315e04b5c0f arrived 11 days late. I want compensation."

Kết luận `late_delivery_seller`, `action_required`, confidence 0.95; hoàn 32.65 BRL.

| Agent | Tool | evidence_ref ở lần final |
|---|---|---|
| order-agent | get_order | `ev_MOCK_Y0oq1unVTfWFNOMrr0LSc6WLa9X6pymr` |
| order-agent | get_order_items | `ev_MOCK_Nhe84EZpqvaPOUMs4aj10Ek17r00K85B` |
| shipment-agent | get_shipment | `ev_MOCK_YuQXb9W-gSerrKcptSklmo9t5QzwMgdy` |
| policy-agent | get_policy | `ev_MOCK_Opa3nwq1HA-TCxoeZ4jNUbXUxKlCb69T` |
| policy-agent | get_policy | `ev_MOCK_iz0GFLaQamreEPi2Oiq7wd_0C-X-JpVb` |
| order-agent | get_seller | `ev_MOCK_7pOxoNjWNcqa66tmKMvCDOXFicboN1Zd` |
| order-agent | get_seller | `ev_MOCK_-dESI-rMwW5n4d3Q5doh_SKY_e1R9S4c` |

Đây là case chưa chắc về trách nhiệm chi tiết: có 2 seller và xung đột delivered_at. Quy tắc hiện tại dùng shipping_limit_date muộn nhất của toàn đơn nên kết luận seller bàn giao muộn, nhưng để party_id null vì chưa chứng minh seller cụ thể. Các seller_id quan sát được: `c1d1ebb4745cc43cb6f05e9c8a705c9a`, `cac4c8e7b1ca6252d8f20b2fc1a2e4af`. Không khẳng định đã đối chiếu đáp án riêng. Cải tiến cần evidence tracking theo item/seller để phân bổ trách nhiệm, rồi hiệu chỉnh confidence từ tập gán nhãn độc lập.

## 4. Giới hạn

| Phần mô phỏng | Hệ quả cụ thể |
|---|---|
| Olist 2016–2018 cộng tình huống tiêm thêm | Refund và lỗi thanh toán không chứng minh tần suất lỗi vận hành thật. |
| Lời khiếu nại tiếng Anh từ mẫu | Từ khóa chưa được kiểm với hội thoại tự nhiên, tiếng Việt, nhiều đơn hoặc nhiều ý định. |
| Gateway local, lỗi ngẫu nhiên | Không đại diện outage kéo dài, lỗi tương quan, tải đồng thời và mất mạng thật. |
| Scorer theo đáp án | Validate/provenance PASS không đồng nghĩa đúng nghiệp vụ 100%; chưa có kết quả scorer đáp án riêng. |

Confidence 0.98 là mức gán theo điều kiện evidence đầy đủ; 0.95 cho conflict đã giải quyết và 0.2 khi thiếu evidence. Chưa hiệu chỉnh bằng tập nhãn độc lập. Fallback CLI không giữ evidence từng phần khi một tool lỗi; có thể cải tiến bằng try_call nếu muốn bảo toàn phần điều tra trước đó.

## 5. Ghi nhận hỗ trợ và kiểm tra

77 tests PASS: 65 tests nền cộng 12 kiểm thử trong checks/test_workflow.py. Các kiểm thử bổ sung dùng dữ liệu tổng hợp cho tiền cent, capture trùng, split, trạng thái chưa capture, biên giây handoff, ngày giao, SLA, conflict và verifier từ chối ref/entity không nhận. Ruff PASS; day24 validate xác nhận đủ 100 output và trace theo schema.

Dùng OpenAI Codex để triển khai workflow, thực thi kiểm tra/thí nghiệm và soạn tài liệu từ số đo thật. Đã đọc README.md, docs/GUIDE.md, docs/mock-server.md, docs/resilience.md, SUBMISSION.md và schema công khai. Không dùng LLM trong runtime solve_case. Không đọc RULES.md theo yêu cầu người dùng. Không thay tests/, contracts/, src/evidence_mock/ hay verify.py; không đọc trực tiếp world/audit để suy luận. Các lệnh build-world/package/verify dùng cơ chế chính thức của starter.

Môi trường Python 3.12.10, Windows; dependency snapshot requirements-lock.txt; hướng dẫn tái lập docs/RUN_LAB.md. Windows Application Control chặn console launcher day24.exe, nên thực thi tương đương bằng .venv/Scripts/python.exe -m student_agent.cli. Key ở .env bị gitignore, không đưa vào báo cáo/Git/ZIP.

## 6. Bonus

Không thực hiện hai bài nâng cao tùy chọn; báo cáo tập trung luồng lab chính.
