# PII Privacy Service · Quá trình phát triển MVP

**Mốc tổng hợp ngày 25/12/2026** · [Đặc tả gốc](PII-Privacy-Service-Coding-Spec.md) · [Kiến trúc](architecture.md) · [Hợp đồng API](openapi.json)

Dịch vụ giúp người dùng kiểm tra dữ liệu cá nhân trước khi gửi văn bản khỏi máy. Phiên bản hiện tại nhận diện tên người bằng GLiNER chạy trên CPU, kiểm tra email, điện thoại và IP bằng các bộ kiểm tra riêng. Người dùng vẫn phải duyệt bản xem trước. Dịch vụ chỉ mô phỏng câu trả lời, không gọi LLM.

Tài liệu này đi theo các lần triển khai và thử nghiệm. Những giai đoạn không ghi nhận lỗi cụ thể được mô tả bằng rủi ro đã kiểm thử. Số liệu của từng phiên bản đi kèm bộ mẫu tương ứng.

## 1. Từ đặc tả đến một vòng xử lý hoàn chỉnh

| Bước | Vấn đề cần giải quyết | Cách làm và bằng chứng |
|---|---|---|
| Xác định phạm vi | Nhãn như `[CONFIDENTIAL]` có thể khiến người dùng hiểu nhầm rằng toàn bộ đoạn đã được bảo vệ. | Chỉ tự động nhận diện `PERSON`, `EMAIL`, `PHONE`, `IP_ADDRESS`. Người dùng chọn thêm `CUSTOM` cho dữ liệu khác. Các nhãn văn bản thông thường được giữ nguyên. |
| Xây dựng bộ che dữ liệu | Thay chuỗi toàn cục có thể che một phần của tên dài hơn hoặc thay nhầm ký tự sau emoji. | Lưu khoảng ký tự `[start, end)` trên văn bản gốc theo Unicode code point. Chỉ gom cùng loại và cùng giá trị chính xác. Dựng lại văn bản theo thứ tự vị trí. Xem [kiểm thử lõi](../tests/test_core.py). |
| Tách che và xóa | Khôi phục nhầm một giá trị đã chọn xóa sẽ làm lộ dữ liệu. | `mask` có ánh xạ phục hồi. `redact` thay bằng `[REDACTED]` và không tạo ánh xạ. Mặc định không cho `keep`. Chỉ khôi phục token hợp lệ trong ánh xạ đã duyệt, đúng một lượt. |
| Quản lý phiên | Hai yêu cầu cùng sửa hoặc duyệt có thể dùng phiên bản cũ. Phiên có thể hết hạn trong lúc xử lý. | Phiên trong RAM, ràng buộc chủ sở hữu, phiên bản và trạng thái. Kiểm tra lại khi ghi thay đổi. TTL mặc định 600 giây. Câu trả lời đầu tiên được phục hồi có thể thử lại y hệt. Xem [kiểm thử phiên](../tests/test_store.py). |
| Đưa lên HTTP | Lỗi xác thực, JSON sai hoặc lỗi mô hình có thể làm lộ nội dung qua phản hồi hay log. | Xác thực bearer, giới hạn dung lượng, lỗi cố định, tắt access log, `no-store` cho dữ liệu. Nếu detector lỗi, trả 503 và không cấp phiên dở dang. Xem [kiểm thử API](../tests/test_api.py). |

**Vòng đời một yêu cầu** đi từ `POST /v1/detect` đến bước kiểm tra và chỉnh sửa bằng `PATCH /v1/sessions/{id}`, duyệt bằng `POST /v1/dehydrate`, phục hồi bằng `POST /v1/rehydrate` và xóa bằng `DELETE /v1/sessions/{id}`. Phiên mới ở trạng thái `review` vẫn có thể chứa thông tin chưa được che. Phục hồi đúng nguyên văn chỉ xác nhận các phép thay thế có thể đảo ngược.

## 2. Chọn detector ban đầu và xử lý dữ liệu có cấu trúc

**Thử nghiệm đầu tiên.** Presidio và spaCy trực tiếp dùng cùng mô hình tiếng Anh nhỏ. Trên 28 văn bản có 31 lượt thực thể, cả hai cùng nhận đúng 7/12 lượt tên, 7/7 email, 5/5 điện thoại và 7/7 IP. Dự án chọn spaCy trực tiếp do ít phụ thuộc hơn và p95 trong lần đo đầu là 8,12 ms so với 14,85 ms của Presidio. Đây là kết quả trên tập nhỏ. [Báo cáo lần đầu](benchmarks.md)

| Triệu chứng quan sát được | Nguyên nhân và bản sửa | Cách kiểm tra |
|---|---|---|
| Một địa chỉ mạng kèm CIDR có thể thành điện thoại. | Bộ tìm số chấp nhận một số dãy chữ số có dấu chấm. Tách địa chỉ bằng `ipaddress` trước khi tìm số điện thoại và loại dạng IPv4 khỏi ứng viên điện thoại. | IPv4, IPv6, CIDR và dữ liệu sai định dạng trong [test_detection.py](../tests/test_detection.py). |
| Tên xuất hiện nhiều lần nhưng có lần chỉ che một phần. | Bản spaCy thử dùng tên nhiều từ đã nhận diện trong cùng yêu cầu để tìm lại lần lặp chính xác. Điều chỉnh biên Unicode, dấu nối và ký hiệu trạng thái. | Hai mẫu phát triển tăng từ 4/6 lên 6/6 lần nhận đủ tên. Sau này phải thu hẹp cách suy rộng vì có tên chung phần đầu. |
| Prompt dài lẫn CSV, JSON và log đôi khi trả `DETECTOR_UNAVAILABLE`. | Các vùng nhận diện có thể chồng lấn. Bộ tách từ đôi khi gộp nhiều trường. Tách email, IP rồi điện thoại trên phần chưa bị chiếm. Với spaCy, chia token đúng ranh giới và khóa trường đã xác thực trước khi chạy NER. Vẫn từ chối xung đột thật sự. | Bộ 200 văn bản xáo trộn từng có 10 ca lỗi, sau sửa đạt 200/200. Đây là số liệu của bản spaCy. [Kiểm thử ranh giới](../tests/test_structured_boundaries.py) |
| IP ngay sau dấu hai chấm bị bỏ qua. Dấu ngoặc mở của số điện thoại bị đưa vào giá trị. | Cho phép nhãn trường phân biệt được với thành phần IPv6. Bỏ dấu mở ngoài không ghép cặp trong kết quả của thư viện, giữ cặp ngoặc mã vùng bên trong. | `IP:192.0.2.55:443` thành `IP:[IP_1]:443`. Số ở trong và ngoài ngoặc dùng cùng token khi giá trị gốc giống nhau. |

Số kiểm thử qua các mốc đã ghi nhận lần lượt là 33, 42, 110 và 149. Số lượng kiểm thử tăng thể hiện phạm vi kiểm tra mở rộng. Độ chính xác nhận diện được đo riêng bên dưới.

## 3. Từ devbox đến Swagger trên máy cá nhân

Máy SSH và devbox có địa chỉ mạng khác nhau. Chuyển tiếp tới cổng 8000 của chính máy SSH không đưa yêu cầu vào đúng dịch vụ trong devbox. Đường dẫn socket cũng chỉ tồn tại khi tiến trình phục vụ đã tạo nó.

```text
Trình duyệt trên máy cá nhân   127.0.0.1:18000/docs
             ↓ SSH LocalForward
Máy SSH                        <thư mục chia sẻ>/.pii-swagger.sock
             ↓ bind mount
Devbox                         /work/.pii-swagger.sock
             ↓
FastAPI                        cùng tiến trình với 127.0.0.1:8000
```

- **Không tìm thấy hostname `pii`**. Máy cá nhân cần mục `Host pii` và `HostName` của máy SSH trong cấu hình OpenSSH. Alias được đọc ở phía máy chạy lệnh SSH.
- **Không tìm thấy socket**. [Launcher](../scripts/devbox.py) tạo socket trên thư mục chung khi khởi động, xử lý socket cũ và dùng khóa để tránh nhiều tiến trình quản lý các kho phiên khác nhau.
- **Đổi mã nhưng kết quả vẫn như cũ**. Tiến trình đang chạy giữ mô hình trong RAM. Hoàn tất các phiên cần giữ, dừng launcher cũ rồi kết nối lại bằng `ssh pii`. Chờ thông báo sẵn sàng trước khi mở [Swagger](http://127.0.0.1:18000/docs). Xem [cách cấu hình đường hầm](../README.md#devbox-over-ssh).

## 4. Từ sửa từng trường hợp đến so sánh mô hình

Các thử nghiệm thủ công cho thấy spaCy có thể nhận cả lời chào, cụm động từ và địa danh thành người. Ngược lại, tên Việt có dấu đôi khi bị bỏ sót hoặc chỉ che một phần. Thêm danh sách từ loại trừ sẽ khó xử lý khi cùng một từ vừa có thể là tên vừa có nghĩa thông thường.

Dự án tạo [500 mẫu tổng hợp](../tests/synthetic_v2.jsonl) gồm 100 mẫu phát triển và 400 mẫu kiểm tra. Trên 400 mẫu, một lần nhận đúng phải trùng loại và cả hai đầu khoảng ký tự. Một tên bị che thiếu vừa tạo ra dự đoán thừa vừa bỏ sót tên đầy đủ.

| Phương án | Đúng / 576 lượt tên | Dự đoán thừa | Bỏ sót | F1 tên người |
|---|---:|---:|---:|---:|
| spaCy trực tiếp | 301 | 97 | 275 | 61,81% |
| Presidio với spaCy | 301 | 97 | 275 | 61,81% |
| XLM-R INT8 | 446 | 66 | 130 | 81,99% |
| GLiNER FP32, một cửa sổ | 485 | 6 | 91 | 90,91% |
| GLiNER FP16, trước cải tiến danh sách | 505 | 0 | 71 | 93,43% |

Cả năm phương án đều tìm đủ 88 email, 80 điện thoại và 80 IP trên tập này. Chỉ có năm giá trị điện thoại khác nhau. Riêng tên Việt trong câu tiếng Anh tăng từ 56/128 lên 120/128. Kết quả đó chưa đo chất lượng hội thoại hoàn toàn bằng tiếng Việt. [So sánh ban đầu](detector-evaluation.md) · [Kết quả FP16](multilingual.md)

## 5. Đưa GLiNER vào API

| Trở ngại | Quyết định kỹ thuật |
|---|---|
| Bản GLiNER số nguyên thử nghiệm trả rỗng cả với mẫu có tên rõ ràng. Bản FP32 nặng và chỉ xử lý được một cửa sổ trong bộ thử ban đầu. | Loại các lượt không hợp lệ khỏi bảng so sánh. Chỉ chuyển API sau khi có bản FP16 chạy được và kiểm tra văn bản dài. |
| ONNX Runtime 1.23.2 lỗi khởi tạo FP16 tại `SimplifiedLayerNormFusion`. | Tắt riêng tối ưu hóa này. Cố định phiên bản, kiểm tra SHA-256 của graph và tokenizer khi khởi động, chạy thử cả bốn loại thực thể. Thiếu hoặc sai file thì health trả 503. |
| Đầu vào cho phép 16.000 ký tự nhưng mô hình giới hạn 512 token. | Đếm token thực, chừa chỗ cho nhãn và token đặc biệt, xử lý các cửa sổ chồng lấn. Giữ tọa độ trên bản gốc khi chuẩn hóa Unicode cho mô hình. Tên qua ranh giới được đối chiếu theo độ tin cậy. |
| Mô hình mới chậm hơn trên CPU. | Dùng một phiên ONNX, tuần tự hóa suy luận và giới hạn số yêu cầu được tiếp nhận. Tránh nạp lại mô hình mỗi lần gọi. |

Mốc này có **156 kiểm thử đạt**. Lần đo 16.000 ký tự mất 30,207 giây. Với 1.024 ký tự và hai client, p95 của API detect là 3,074 giây. Cả 120 yêu cầu trong lần đo HTTP thành công. Mức sử dụng bộ nhớ đỉnh của tiến trình API khoảng 1,60 GiB. Các số đo tốc độ này thuộc bản trước cải tiến danh sách và phụ thuộc tải devbox.

## 6. Sửa lỗi tên trong danh sách và giữ nhất quán trong một yêu cầu

**Dấu hiệu từ lần thử thủ công.** Trên cùng văn bản dài do người dùng kiểm tra, GLiNER đã tìm đúng cả 5 lần xuất hiện của một tên mà spaCy bỏ sót hoàn toàn. Tuy vậy, 13 dòng tên ở phần danh sách vẫn hiện nguyên văn. Có tên được nhận diện trong câu văn nhưng bị bỏ qua khi đứng riêng. Có trường hợp tên dài bị che đến hết phần trùng với tên ngắn rồi để lộ từ cuối. Các quan sát này đến từ phản hồi người dùng, chưa có kết quả chạy lại chính văn bản đó với bản mới nhất.

Bộ tách từ cũ bỏ qua khoảng trắng, gồm cả xuống dòng. Mô hình có thể đọc hai hàng liền nhau như một dãy từ liên tục. Để kiểm tra giả thuyết này, dự án tạo bộ mẫu riêng có các tên chung phần đầu, dấu tiếng Việt tổ hợp, dòng trống, CRLF, dấu đầu dòng, tên lặp trong câu và các dòng đối chứng như địa danh hoặc nhãn công việc.

### Cách xử lý hiện tại

1. **Giữ ngữ cảnh khi chia đoạn.** Nếu phải cắt vì giới hạn token, ưu tiên ranh giới đoạn rồi đến dòng ở phần tư cuối cửa sổ. Hai cửa sổ vẫn có phần chung để model nhìn thấy tên nằm ngang chỗ cắt.
2. **Nhận diện lại có chọn lọc.** Tìm cụm từ hai dòng ngắn liên tiếp, mỗi dòng có 2–12 từ cách nhau bằng khoảng trắng, tối đa 128 ký tự sau khi bỏ khoảng trắng ngoài và dấu đầu dòng. Bỏ qua một số dấu phân cách trường. Cấu trúc này chỉ chọn phần cần đọc lại. GLiNER vẫn quyết định đâu là tên.
3. **Tạo ngữ cảnh tạm.** Chỉ ghép các dòng chưa được xác nhận, dùng dấu phẩy giữa hai dòng và dấu chấm giữa hai cụm. Chạy lại chính mô hình cục bộ theo giới hạn cửa sổ. Chỉ lấy kết quả khớp trọn một dòng. Dấu phân cách tạm không xuất hiện trong bản xem trước.
4. **Đối chiếu trong phạm vi một yêu cầu.** Khôi phục các lần bỏ sót khi cả dòng giống hệt tên đã xác nhận. Trong câu văn, chỉ mở rộng dự đoán hiện có nếu bắt đầu cùng vị trí, khớp toàn bộ tên đã xác nhận và thỏa điều kiện biên. Không tự gộp khác dấu, khác chính tả hay khác danh xưng.
5. **Bảo toàn vùng đã che.** Chỉ thay các vùng tên nằm trọn bên trong vùng mới. Bỏ qua đề xuất bổ sung nếu lấn vùng có cấu trúc hoặc cắt ngang dự đoán cũ. Việc kiểm tra xung đột gốc vẫn diễn ra trước khi bổ sung. Không tạo từ điển dùng chung giữa các phiên.

Ví dụ, nếu có hai dòng `Ada Bell` và `Ada Bell Lee`, kết quả cho dòng đầu không đủ để che riêng phần `Ada Bell` trong dòng sau. Khi mô hình xác nhận tên dài, hai dòng có hai placeholder. Kiểm tra chi tiết trong [mã đối chiếu](../app/list_context.py) và [kiểm thử biên tên](../tests/test_list_context.py).

### Đo trước và sau

Mỗi bộ có 24 văn bản gồm 18 danh sách có tên và 6 văn bản đối chứng, tổng cộng 252 lượt tên. Bộ thứ hai đổi hạt giống sinh dữ liệu sau khi chọn cách xử lý. Hai bộ dùng chung khuôn mẫu và vốn từ nên chưa đại diện cho mọi danh sách thực tế.

| Bộ mẫu | Phiên bản | Đúng | Thừa | Bỏ sót | F1 | Nhóm tên lặp được che đủ |
|---|---|---:|---:|---:|---:|---:|
| Phát triển | [Trước](../benchmarks/results/lists/before.json) | 218 | 22 | 34 | 88,62% | 57/72 |
| Phát triển | [Sau](../benchmarks/results/lists/after.json) | 242 | 4 | 10 | 97,19% | 68/72 |
| Kiểm tra bổ sung | [Trước](../benchmarks/results/lists/check-before.json) | 221 | 23 | 31 | 89,11% | 63/74 |
| Kiểm tra bổ sung | [Sau](../benchmarks/results/lists/check-after.json) | 242 | 8 | 10 | 96,41% | 71/74 |

Thử đọc lại cả cụm đạt 231/252 trên bộ phát triển. Khi chỉ đọc lại các dòng chưa được xác nhận, kết quả tăng lên 242/252. Trên bộ kiểm tra bổ sung, số lượt tên bị che sai ranh giới giảm từ 24 xuống 9. Có thể có một vùng dự đoán chạm nhiều tên nên số lượt sai ranh giới không nhất thiết bằng số dự đoán thừa. Bản mới phục hồi chính xác 48/48 văn bản và không đánh dấu nhầm văn bản đối chứng nào trong 12 văn bản đối chứng.

**Chi phí.** P95 trên bộ phát triển tăng từ 0,80 lên 1,82 giây. Trên bộ kiểm tra bổ sung chạy tuần tự, p50 tăng từ 0,73 lên 1,12 giây và p95 tăng từ 1,09 lên 1,64 giây. Tổng thời gian CPU của 24 văn bản tăng từ 18,31 lên 27,10 giây. Một lần đo văn bản 16.000 ký tự mất 56,905 giây khi máy đồng thời chạy benchmark. Đây là phép đo đơn lẻ dưới tải khác lần trước. Không thể quy toàn bộ chênh lệch cho thay đổi thuật toán. Bộ 500 mẫu cũ không chứa cụm dòng phù hợp để kích hoạt lượt hai. Vì vậy, số liệu mới được báo cáo riêng cho danh sách.

## 7. Môi trường triển khai, giới hạn và trạng thái xác minh

| Hạng mục | Sự cố, hành động và tình trạng |
|---|---|
| Kiểm thử cục bộ | Bản mới nhất đạt **169/169** kiểm thử khi tắt mạng ngoài. Còn hai cảnh báo API sắp ngừng hỗ trợ từ Starlette và spaCy trong bộ thử đối chứng. |
| Swagger và curl | Swagger dùng tài nguyên cục bộ. Chromium từng dừng do thiếu phông chữ. Cấu hình Fontconfig trỏ tới bộ DejaVu có sẵn rồi chạy lại thành công. Curl và Swagger đã qua vòng đầy đủ ở mốc GLiNER FP16. Sau thay đổi danh sách, đã chạy kiểm thử API tự động, chưa chạy lại trình duyệt. |
| Docker | Lần dựng trước gặp lỗi quyền `unshare`. Ở lần kiểm tra bản FP16, devbox thiếu socket Docker và ổ đĩa không đủ chỗ cho bản sao mô hình. Chưa xác minh image cuối, dung lượng image, Compose và khởi động ngoại tuyến. |
| Podman | Thử dựng trước vướng ánh xạ GID khi giải nén và quyền đặt nhóm bổ sung. Máy SSH chạy được container devbox không chứng minh dựng được image dịch vụ ngay trong devbox. Chưa đạt tiêu chí A01. |
| Giấy phép | Mô hình gốc công bố Apache 2.0. Cần xác minh điều kiện phân phối của bản chuyển đổi ONNX trước khi phát hành image. Xem [nguồn mô hình và phiên bản](multilingual.md#installation-and-isolation). |
| Chất lượng tên | Còn 10/252 lượt tên chưa khớp chính xác trên bộ kiểm tra bổ sung. Danh xưng, tên một từ, dòng dài hoặc khác dấu có thể phát sinh nhóm riêng. Vẫn cần người dùng duyệt trước khi gửi. |

## 8. Cách kiểm tra lại

Tại thư mục gốc, dùng môi trường đã cài `dev.txt`. Chỉ chạy `python -m scripts.prepare_model` khi cần chuẩn bị mô hình. Bước này cần mạng nếu thiếu tệp hợp lệ. Sau đó, trên Linux có hỗ trợ user namespace, chạy tuần tự các lệnh sau.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
unshare -Urn .venv/bin/python -m pytest -q
unshare -Urn .venv/bin/python -m benchmarks.lists --baseline
unshare -Urn .venv/bin/python -m benchmarks.lists
unshare -Urn .venv/bin/python -m benchmarks.lists --seed 7919 --baseline
unshare -Urn .venv/bin/python -m benchmarks.lists --seed 7919
```

So sánh `sha256` của hai lần chạy cùng bộ mẫu trước khi đối chiếu kết quả. `--baseline` dùng GLiNER một lượt trên các văn bản vừa một cửa sổ. Phép so sánh này đo thay đổi nhận diện danh sách. Kiểm thử riêng xác minh cách chọn điểm chia đoạn dài. Các hướng dẫn dựng và kiểm tra container nằm trong [README](../README.md#tests-and-measurements).

## Cập nhật ngày 28/12/2026

- Sửa nhận diện IPv4 sau nhãn như `db:`, `add:`, `feed:` và giữ dấu chấm lửng bên ngoài email, IP. Bổ sung kiểm thử trên GLiNER thật với năm kiểu phân cách. Khi thêm CUSTOM cùng giá trị, hành động bị cấm trả 403, xung đột giữa các hành động được phép trả 422.
- [Cấu hình CPU và log](../README.md#cpu-and-diagnostics) giữ mặc định một luồng và tắt log. [Thử nghiệm 1, 2, 4 và 8 luồng](multilingual.md#cpu-thread-experiment) cho trung vị thấp nhất với hai luồng trên mẫu 1.024 ký tự. Chưa đo lại p95 API nhiều client.
- 198 kiểm thử đạt, còn hai cảnh báo Starlette và spaCy. Kiểm tra checksum Swagger đạt. Máy chủ tạm trên loopback với hai luồng đã chạy đủ detect, PATCH, dehydrate, rehydrate và DELETE. Chưa chạy lại giao diện Chromium.
- A01 vẫn chưa xác minh. Cả hai lần gọi script dừng trước bước build vì thiếu Docker và Podman. Script hiện chạy thêm [kiểm tra HTTP](../scripts/offline_check.py) trong container tắt mạng. [Bảng nguồn gốc](research.md#active-model-and-inference-dependencies) ghi nhận README đúng revision của bản chuyển đổi chưa khai báo giấy phép riêng.

## Kiểm tra lại tên theo câu

Trong mẫu email tiếng Việt, lượt đầu bỏ sót cách gọi ngắn và tên người ký. [Bước bổ sung](../app/local_context.py) chỉ sử dụng từ và dự đoán trong chính yêu cầu. GLiNER phải xác nhận lại trên một đoạn ngắn của văn bản gốc. Mỗi yêu cầu được kiểm tra thêm tối đa bốn đoạn, mỗi đoạn tối đa 128 ký tự Unicode. Chi phí suy luận có thể tăng. [Quyết định kỹ thuật](decisions.md#bounded-sentence-checks-for-person)

Trên mẫu dùng khi phát triển, số vị trí PII được che tăng từ 11/13 lên 13/13. Tên ngắn có placeholder riêng để phục hồi nguyên văn và tránh gán nhầm danh tính. Hai mẫu khác có cách gọi ngắn cũng được kiểm tra bằng model thật. Xem [kiểm thử GLiNER](../tests/test_gliner.py) và [kiểm thử ranh giới](../tests/test_local_context.py).

Một thử nghiệm ban đầu đánh dấu nhầm tên phòng ban. Bản hiện tại chỉ kiểm tra thêm nếu có tên nhiều từ đã được xác nhận trong văn bản. Điều này cũng có thể khiến chữ ký đứng riêng bị bỏ sót. Các dự đoán sai từ lượt đầu vẫn được giữ nguyên để tránh mất phần đã che. Đây là kiểm thử hồi quy, chưa đủ để công bố độ chính xác chung cho tiếng Việt.

Kiểm tra cục bộ đạt 212/212 test, còn hai cảnh báo Starlette và spaCy. Với hai luồng, 100 mẫu đối chứng thuộc nhóm `controls` của synthetic_v2 không có PERSON thừa. Bộ danh sách phát triển (seed 1953) đạt 243 đúng, 4 thừa, 9 bỏ sót, phục hồi đúng 24/24 tài liệu. Chưa chạy lại toàn bộ synthetic_v2 hay đo p95 API cho thay đổi này.

## Tên gọi ngắn đứng độc lập trong hội thoại

Mẫu chat có 13 vị trí cần che. Trước đây hệ thống bỏ sót hai lần gọi Kiệt và một lần gọi Hân. Bước mới đề xuất kiểm tra từ cuối của họ tên đã phát hiện trong cùng yêu cầu. GLiNER phải nhận diện đúng riêng từ đó trong mệnh đề gốc. Không tự gán người được nhắc đến cho một họ tên đầy đủ. Mẫu này dùng hết ngân sách bốn đoạn bổ sung và che đủ 13/13 vị trí khi thử với hai luồng.

[Kiểm thử](../tests/test_gliner.py) bao gồm các trường hợp tên người trùng một phần với địa danh và trường hợp từ chỉ quốc gia. Một câu thử khác nhắc hai người cùng tên Hân vẫn bị bỏ sót ở lần gọi ngắn. Người dùng cần kiểm tra preview và bổ sung CUSTOM nếu cần. Chưa đo p95 sau thay đổi này.
