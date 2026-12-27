"""
ICTC Keygen CLI (Cong cu cap Key ban quyen noi bo cho Quan tri vien ICTC).
Khong dong goi file nay vao bo cai dat phat hanh cho khach hang.

Cach dung:
  python tools/ictc_keygen.py --hwid ICTC-A1B2-C3D4 --tier PRO --days 365
  python tools/ictc_keygen.py --hwid ICTC-A1B2-C3D4 --tier ENT --days 0   (Vinh vien)
  python tools/ictc_keygen.py --this-pc --tier ENT --days 0
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.licensing import generate_license_key, get_machine_hwid


def main():
    parser = argparse.ArgumentParser(description="ICTC Camera An Ninh AI — License Key Generator")
    parser.add_argument("--hwid", type=str, default="", help="Mã máy khách hàng (VD: ICTC-A1B2-C3D4 hoặc ALL00000 cho key nội bộ)")
    parser.add_argument("--this-pc", action="store_true", help="Tạo key cho chính máy hiện tại")
    parser.add_argument("--tier", type=str, default="PRO", choices=["PRO", "ENT", "ENTERPRISE"], help="Gói bản quyền")
    parser.add_argument("--days", type=int, default=365, help="Số ngày hiệu lực (0 = Vĩnh viễn)")
    args = parser.parse_args()

    hwid = get_machine_hwid() if args.this_pc else args.hwid.strip()
    if not hwid:
        print("Lỗi: Vui lòng truyền --hwid <MÃ_MÁY> hoặc --this-pc")
        sys.exit(1)

    key = generate_license_key(hwid=hwid, tier=args.tier, days=args.days)
    exp_txt = "Vĩnh viễn (LIFETIME)" if args.days <= 0 else f"{args.days} ngày"
    print("==========================================================")
    print("  ICTC CAMERA AN NINH AI — KEY BẢN QUYỀN CHÍNH THỨC       ")
    print("==========================================================")
    print(f"  Mã máy (HWID) : {hwid}")
    print(f"  Gói bản quyền : {args.tier.upper()}")
    print(f"  Thời hạn      : {exp_txt}")
    print(f"  LICENSE KEY   : {key}")
    print("==========================================================")


if __name__ == "__main__":
    main()
