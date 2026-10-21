"""Generated synthetic evaluation set and recorded expected objective responses."""

from io import BytesIO
from typing import Any

from ocr_fixtures import FILE_ID
from PIL import Image, ImageDraw

CASES = {
    "grocery": ("SYNTHETIC GROCER", "Milk 4.29\nBread 3.00", "7.29", None),
    "restaurant": ("SYNTHETIC DINER", "Meal 20.00\nTip 4.00", "24.00", "4.00"),
    "amazon": ("Amazon SYNTHETIC ORDER", "Notebook 9.99", "9.99", None),
    "price_tag": (None, "SYNTHETIC WIDGET 2.49", None, None),
    "utility_pdf": ("SYNTHETIC ELECTRIC", "Service 35.50", "35.50", None),
    "email": ("SYNTHETIC EMAIL INVOICE", "Hosting 10.00", "10.00", None),
    "venmo": (None, "SYNTHETIC Venmo payment to Alex 12.00", "12.00", None),
    "zelle": (None, "SYNTHETIC Zelle payment from Sam 30.00", "30.00", None),
    "refund": ("SYNTHETIC REFUND", "Returned shirt -15.00", "15.00", None),
}


def synthetic_case(kind: str) -> tuple[bytes, str, dict[str, Any]]:
    merchant, lines, total, tip = CASES[kind]
    text = f"{merchant or 'SYNTHETIC PARTIAL EVIDENCE'}\n{lines}"
    if kind != "price_tag":
        text += "\n2026-10-01\nUSD"
    if total:
        text += f"\nTotal USD {total}"
    pages = [Image.new("RGB", (700, 500), "white")]
    ImageDraw.Draw(pages[0]).text((20, 20), text, fill="black")
    if kind == "utility_pdf":
        pages.append(Image.new("RGB", (700, 500), "white"))
        ImageDraw.Draw(pages[1]).text(
            (20, 20), "SYNTHETIC ELECTRIC\nPage 2\nMeter 42 kWh", fill="black"
        )
        text += "\nPage 2\nMeter 42 kWh"
    output = BytesIO()
    if kind == "utility_pdf":
        pages[0].save(output, "PDF", save_all=True, append_images=pages[1:])
    else:
        pages[0].save(output, "PNG")

    def field(value: object) -> dict[str, object]:
        return {"value": value, "confidence": "0.99", "sources": [str(FILE_ID)]}

    result: dict[str, Any] = {"raw_text": text, "items": [], "overlaps": []}
    if merchant:
        result["merchant_raw"] = field(merchant)
    if kind != "price_tag":
        result["date_raw"] = field("2026-10-01")
    if total:
        result["total"] = field({"amount": total, "currency": "USD"})
    if tip:
        result["tip"] = field({"amount": tip, "currency": "USD"})
    if kind in {"venmo", "zelle"}:
        result["payment_raw"] = field(lines)
    else:
        for index, line in enumerate(lines.splitlines()):
            description, amount = line.rsplit(" ", 1)
            result["items"].append(
                {
                    "raw_description": description,
                    "total_amount": amount,
                    "confidence": "0.99",
                    "sources": [
                        {
                            "evidence_file_id": str(FILE_ID),
                            "line_index": index,
                            "raw_text": line,
                            "confidence": "0.99",
                        }
                    ],
                }
            )
    return (
        output.getvalue(),
        "application/pdf" if kind == "utility_pdf" else "image/png",
        result,
    )
