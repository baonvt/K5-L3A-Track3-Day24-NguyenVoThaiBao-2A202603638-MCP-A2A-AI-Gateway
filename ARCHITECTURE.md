# Architecture Record · Day 24 · Track 3

Nguyễn Võ Thái Bảo · 2A202603638. Runtime dùng luật xác định, không cần LLM hay GPU.

## 1. Luồng hệ thống

```mermaid
flowchart TD
    I[inputs JSON] --> C[Coordinator: solve_case]
    C --> O[Order / Item specialist]
    C --> P[Payment specialist]
    C --> S[Shipment specialist]
    C --> R[Refund specialist]
    C --> L[Policy specialist]
    O & P & S & R & L --> G[ResilientGateway]
    G --> MCP[MCP Evidence Gateway]
    MCP --> E[Case-local evidence mailbox]
    E --> D[Domain Decision]
    D --> V[Verifier: no tools]
    V --> OUT[Schema validated output]
    OUT --> ZIP[package + provenance verification]
    C & E & V --> T[Observable trace]
```

CLI xử lý tuần tự 100 case. Coordinator lấy order_id từ referenced_order_ids,
không suy đoán từ số tiền trong lời khách. Từ khóa chỉ chọn miền điều tra;
trạng thái đơn, tiền và ngày giao phải lấy qua MCP. Đơn không tồn tại kết thúc sớm
bằng evidence found=false. Không có truy cập trực tiếp dữ liệu server trong workflow.

## 2. Phân quyền

| Actor | Input | Quyền và trách nhiệm | Handoff |
|---|---|---|---|
| Coordinator | Case JSON | Chọn nhánh, giao việc, ghép Decision thành output; không tự gọi raw MCP | CHECK_DRAFT cho verifier |
| order-agent | case_id, order_id/seller_id | get_order, get_order_items, get_seller; trạng thái, tổng giá, seller từ item | EVIDENCE_FOUND / ENTITY_NOT_FOUND |
| payment-agent | order_id, items, payment policy | get_payments; nhóm captures theo authorization_id và amount, so tổng với hàng + ship | duplicate_charge / payment_mismatch / valid_split_payment |
| shipment-agent | order, items, delivery policy | get_shipment; ngày giao theo lịch, handoff theo timestamp | late_delivery_seller / late_delivery_logistics / unsupported_claim |
| refund-agent | order_id, received_at, SLA policy | get_refunds; failed reissue, pending trong SLA không hoàn lần nữa | refund_failed / refund_pending / insufficient_evidence |
| policy-agent | topic | Chỉ get_policy; policy được trích dẫn và kiểm nội dung trước áp công thức | policy_decided |
| verifier | Draft và mailbox evidence | Không có tool; kiểm tiền, scope, ref, entity, status, confidence, schema | PASS hoặc DOWNGRADED_INVALID_DRAFT |

Các specialist là vai trò phần mềm trong cùng process, không phải các mô hình độc lập.
Investigation.query thực thi allowlist tool theo actor. Các hàm payment_decision,
shipment_decision, refund_decision trả Decision có issue/status/confidence/cause/party/lines/actions.
Order specialist kết luận canceled/unavailable từ order + captured payment + refund policy.
Unavailable không có item giữ seller_ids rỗng, không đoán seller_id; trách nhiệm ở cấp seller
với party_id null. Nhiều seller không đủ căn cứ quy riêng một seller thì giữ party_id null.

## 3. Giao tiếp

Mỗi query có envelope nội bộ actor, tool, case_id và args được lấy từ input/evidence.
Coordinator emit task_assigned; specialist nhận data/evidence_ref từ gateway,
emit tool_result_consumed rồi handoff. Sau khi đánh giá miền, handoff ghi issue code
và confidence. Không ghi lời khách, prompt hay dữ liệu cá nhân vào trace.

Mailbox tồn tại trong một lần solve_case. Evidence wire không có field case_id;
mailbox gắn metadata case_id của request nội bộ. Server kiểm scope request;
gateway idempotency key bao gồm case_id. CLI forget_case sau mỗi case.
Luồng hữu hạn, không vòng lặp giao việc; truy vấn seller chỉ lấy ID thật từ item.

## 4. Evidence và quyết định

EvidenceGateway kiểm evidence contract ngay khi nhận response. Chỉ ref thật được lưu,
được emit tool_result_consumed và được output trích dẫn. Nhánh delivery gọi data_sources
khi order và shipment khác delivered_at; chọn shipment theo policy, ghi data_conflicts,
giảm confidence từ 0.98 xuống 0.95. Không có policy thì chuyển điều tra thủ công.

Payment dùng Decimal làm tròn cent, bỏ qua authorization chưa captured. Duplicate là
cùng authorization và amount; hoàn các capture thừa sau capture đầu. Split hợp lệ cần
nhiều capture và tổng bằng hàng + freight. Overcharge hoàn chênh lệch. Pending refund
so với received_at lịch sử của case; deadline expected_by hoặc requested_at + processing_days.
Pending quá hạn và trạng thái lạ chuyển needs_investigation, không tự cấp thêm refund.

Giao trễ so delivered.date() với estimated.date(). Trách nhiệm seller nếu
handed_to_carrier_at lớn hơn shipping_limit_date muộn nhất, tính đến giây.
Bồi hoàn đúng tổng freight, không dùng số ngày/số tiền khách tự khai.

## 5. Chính sách lỗi

| Failure | Retry | Fallback / trace |
|---|---|---|
| MCP timeout / 5xx / 429 | Gateway tối đa 3 attempts, exponential backoff + jitter, timeout 60 giây | GatewayError; CLI tiếp tục case kế; FALLBACK_TOOL_TRANSIENT |
| Invalid request / tool not found | Không retry | Fallback của CLI với mã phân loại gateway |
| Entity found=false | Không cần retry | ORDER_NOT_FOUND, confidence 0.2, hoàn 0, trích ref vắng mặt |
| Evidence contract hỏng | Không sử dụng response | Fallback invalid_response |
| Conflict nguồn | Hỏi data_sources | Chọn shipment khi policy cho phép; thiếu policy chuyển review |
| Draft sai bất biến | Không retry | DOWNGRADED_INVALID_DRAFT, hoàn 0, giữ ref đã nhận |
| LLM lỗi | Không áp dụng runtime này | Có gateway LLM của starter được kiểm trong simulate, workflow dùng luật |

Khi hết retry, CLI fallback không giữ evidence đã nhận trước lỗi; đây là giới hạn
của luồng fallback dùng lại từ starter. Không tự tạo evidence để bù phần thiếu.

## 6. Verifier

- Tổng refund_lines khớp recommended_refund_brl bằng Decimal, từng dòng không âm.
- no_action không có hoàn tiền; action_required có action.
- Confidence trong [0,1]; insufficient_evidence cần needs_investigation, confidence ≤ 0.4, hoàn 0.
- Kết luận có nội dung cần evidence; mọi ref thuộc mailbox case hiện tại.
- Entity ảnh hưởng, entity refund, party_id phải có trong data đã nhận.
- JSON Schema được kiểm trước emit verification_completed, CLI kiểm lại trước ghi file.

Provenance ngoài process do day24 package và day24 verify kiểm với audit server.
Verifier nội bộ kiểm cấu trúc và liên kết; không thay thế scorer nghiệp vụ riêng của khóa học.

## 7. Tái lập và kiểm thử

Python 3.12.10, dependency snapshot requirements-lock.txt. Cấu hình .env bị gitignore;
không cần key LLM. Một case mỗi lượt, một MCP call đang chạy trong workflow;
không đổi backoff/retry của starter. Lỗi server ngẫu nhiên, CLI không có seed flag;
các số đo là một quan sát mỗi điều kiện, không cam kết giống hệt khi chạy lại.

Lệnh đầy đủ: docs/RUN_LAB.md. Kiểm thử: pytest -q tests checks, ruff trên workflow và checks,
day24 validate, simulate, package, verify. checks/test_workflow.py dùng dữ liệu tổng hợp
để kiểm lỗi số thực, duplicate so với split, biên giây handoff, biên ngày giao, SLA,
nguồn mâu thuẫn và verifier từ chối ref/entity không nhận được.

Dự đoán đã commit trước thí nghiệm tại 62dfef8. Lần cuối luôn chạy server fault=0
với note final; results/runs.csv gắn mỗi lần chạy với SHA-256 rút gọn của workflow.py.
