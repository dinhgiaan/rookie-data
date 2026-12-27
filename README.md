# rookie-data

Dữ liệu xe cho app [Rookie](https://github.com/dinhgiaan/rookie): hãng, dòng, đời, màu, giá, thông số, mô tả, tên gọi khác và ảnh.

## App đọc gì

| File | Nội dung |
|---|---|
| `manifest.json` | Ngày cập nhật, mã sha256 và dung lượng của file dữ liệu. App đọc file này trước |
| `vehicle-catalog.json` | Toàn bộ dữ liệu. Mỗi mục ghi nguồn trong `sourceIds` |
| `images/` | Ảnh xe nền trong suốt. Tác giả và giấy phép nằm cạnh tên ảnh trong dữ liệu |

Repo này công khai. Không commit khóa, token, thông tin gara, khách hàng hay người bán.

## Giấy phép ảnh

Ảnh lấy từ Wikimedia Commons, đã tách nền, cắt gọn và che biển số. Mỗi ảnh giữ giấy phép gốc, phần lớn là CC BY-SA. Tác giả, giấy phép và trang gốc nằm ở mục `image` trong `vehicle-catalog.json`. Dùng lại ảnh thì phải ghi các thông tin đó.

Tên và logo hãng xe thuộc về chủ sở hữu. Repo này không liên quan tới các hãng.

## Cập nhật hằng ngày

Workflow [update](.github/workflows/update.yml) chạy khoảng 4 giờ sáng giờ Việt Nam.

| Dữ liệu | Nguồn | Nhịp |
|---|---|---|
| Giá niêm yết, thông số, mô tả dòng xe | VnExpress V-Car | Mỗi ngày |
| Dòng xe mới, đời mới của các hãng đã có | VnExpress V-Car | Mỗi ngày, tự thêm |
| Khoảng giá xe cũ theo năm | Tin rao Bonbanh | Mỗi ngày quét một phần bảy, hết một vòng trong 7 ngày |
| Màu, đời cũ, tiểu sử hãng, tên gọi khác, ảnh | Web hãng, Wikipedia, báo, Wikimedia Commons | Sửa tay |

- Trang tải hỏng thì giữ số cũ, trường `asOf` vẫn là ngày cũ.
- Giá xe cũ là khoảng giá rao sau khi bỏ 10% thấp nhất và 10% cao nhất, cần ít nhất 3 tin. Đây không phải giá bán thật.
- Không lưu tên, số điện thoại hay địa chỉ người bán.
- Workflow báo đỏ khi có nguồn không đọc được quá 30% số trang.

## Sửa tay

1. Sửa `vehicle-catalog.json`. Thiếu nguồn thì bỏ trường, không điền theo trí nhớ. `id` đã có thì không đổi. Quy ước từng trường ở [docs/vehicle-catalog.md](https://github.com/dinhgiaan/rookie/blob/main/docs/vehicle-catalog.md) của repo app.
2. Dòng xe đọc trang nào khai báo ở `data/pages.json`. `include`, `exclude` lọc tin Bonbanh theo tên.
3. Chạy các lệnh dưới rồi commit. Lệnh đầu ghi lại `manifest.json`, thiếu bước này app sẽ từ chối file.

```bash
python3 scripts/update.py --manifest-only
python3 scripts/check_vehicle_catalog.py vehicle-catalog.json images
python3 -m unittest discover tests
```
