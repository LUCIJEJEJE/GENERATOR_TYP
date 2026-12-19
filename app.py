import streamlit as st
import fitz
import csv
import io
import re
import zipfile

# --- 1. NASTAVENÍ STRÁNKY ---
st.set_page_config(page_title="Generátor typovek z pConu", page_icon="🪑", layout="centered")
st.title("🪑 Generátor typovek pro InDesign")
st.write("Nahraj PDF export z pConu. Aplikace z něj vybere obrázky, přeloží popisky do češtiny, převede rozměry na mm a vygeneruje ZIP připravený pro Data Merge v InDesignu.")

# --- 2. SLOVNÍK PRO PŘEKLAD POPISKŮ ---
PREKLADY = {
    "Net weight:": "Čistá hmotnost:",
    "Gross weight:": "Hrubá hmotnost:",
    "Seat depth:": "Hloubka sedáku:",
    "Seat height:": "Výška sedáku:",
    "Tabletop colour:": "Barva stolové desky:",
    "Metal elements:": "Kovové prvky:",
    "Solid wood elements:": "Dřevěné prvky:",
    "Upholstery category:": "Kategorie čalounění:",
    "Upholstery group:": "Skupina čalounění:",
    "Upholstery:": "Čalounění:",
    "Colour fabric:": "Barva látky:",
    "Colour seat:": "Barva sedáku:",
    "Colour back:": "Barva opěráku:",
    "Colour headrest:": "Barva opěrky hlavy:",
    "Upholstery colour:": "Barva čalounění:",
    "Price group:": "Cenová skupina:",
    "Fabric:": "Látka:",
    "Flame retardant foam:": "Nehořlavá pěna:",
    "Shelves and dividers colour:": "Barva polic a děličů:",
    "Carcass colour:": "Barva korpusu:",
    "Metal colour:": "Barva kovu:",
    "Metal feet:": "Kovové podnoží:",
    "Power plug:": "Napájecí zástrčka:",
    "Frame and leg colour:": "Barva rámu a nohou:",
    "Armrests:": "Područky:",
    "Castors / Gliders:": "Kolečka / kluzáky:",
    "Base:": "Podnož:",
    "coat hanger:": "Věšák:",
    "Headrest:": "Opěrka hlavy:",
    "Foot ring:": "Opora nohou:",
    "Mediaport:": "Mediaport:",
    "recommended": "doporučeno",
    "without": "bez",
    "none": "žádný",
}

# --- 3. SLOVNÍK TYPŮ NÁBYTKU ---
TYP_PRODUKTU = [
    ("swivel conference chair", "konferenční židle"),
    ("swivel chair", "kancelářská židle"),
    ("conference chair", "konferenční židle"),
    ("office chair", "kancelářská židle"),
    ("armchair", "křeslo"),
    ("lounge chair", "křeslo"),
    ("multifunctional stool", "vysoká stolička"),
    ("stool", "stolička"),
    ("side table", "odkládací stolek"),
    ("coffee table", "konferenční stolek"),
    ("table", "stůl"),
    ("2-desk bench", "dvojmístný pracovní stůl"),
    ("telescopic frame", "výškově nastavitelný stůl"),
    ("desk", "pracovní stůl"),
    ("bookcase", "otevřená skříň"),
    ("cabinet", "skříň"),
    ("sofa", "pohovka"),
    ("corner", "rohová pohovka"),
    ("bench", "lavice"),
    ("screen", "paraván"),
]

def preloz_text(text):
    for en, cz in PREKLADY.items():
        text = text.replace(en, cz)
    return text

def extrahuj_rozmer_mm(text):
    w = re.search(r"Width:\s*(\d+(?:[.,]\d+)?)", text)
    d = re.search(r"Depth:\s*(\d+(?:[.,]\d+)?)", text)
    h = re.search(r"Height:\s*(\d+(?:[.,]\d+)?)", text)
    if w and d and h:
        def to_mm(val):
            return int(round(float(val.replace(",", ".")) * 10))
        return f"{to_mm(w.group(1))} × {to_mm(d.group(1))} × {to_mm(h.group(1))} mm"

    m = re.search(r"\((\d{3,4})\s*[x×]\s*(\d{3,4}),?\s*H\s*=\s*(\d{3,4})\)", text)
    if m:
        return f"{m.group(1)} × {m.group(2)} × {m.group(3)} mm"
    return ""

def vycisti_specifikaci(radky):
    ciste = []
    for r in radky:
        rl = r.strip().lower()
        if rl.startswith(("dimensions [cm]:", "rozměry [cm]:", "width:", "šířka:", "depth:", "hloubka:", "height:", "výška:")):
            continue
        if re.match(r"^\d+\s*/\s*\d+", rl):
            continue
        if "side table -" in rl or "cactus side table" in rl:
            continue
        ciste.append(r.strip())
    return ciste

def sestav_nazev_typovky(kod_nazev, vyrobce_kolekce, specifikace_raw):
    if "|" in vyrobce_kolekce:
        kolekce = vyrobce_kolekce.split("|")[-1].strip()
    else:
        kolekce = vyrobce_kolekce.strip()

    celek = f"{kod_nazev} {specifikace_raw}".lower()
    typ = ""
    for en_klic, cz_typ in TYP_PRODUKTU:
        if en_klic in celek:
            typ = cz_typ
            break

    if typ and kolekce:
        return f"{typ}_{kolekce.upper()}"
    return typ or kolekce.upper()

def zpracuj_pdf(pdf_bytes):
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    items = []
    image_data = []  # (filename, bytes)
    seen_xrefs = set()
    item_counter = 1

    for page_num, page in enumerate(doc):
        page_images = []
        for img in page.get_images(full=True):
            xref = img[0]
            rects = page.get_image_rects(xref)
            if not rects or xref in seen_xrefs:
                continue
            bbox = rects[0]
            if bbox.width < 25 or bbox.height < 25:
                continue
            if bbox.y1 < 55 and page_num == 0:
                continue

            base_image = doc.extract_image(xref)
            page_images.append({
                "xref": xref,
                "bbox": bbox,
                "bytes": base_image["image"],
                "ext": base_image["ext"]
            })
            seen_xrefs.add(xref)

        page_images.sort(key=lambda x: x["bbox"].y0)

        blocks = page.get_text("blocks")
        text_blocks = [
            b for b in blocks
            if b[6] == 0 and b[1] > 40 and "PREMIER interiors" not in b[4]
            and "Zodpovědná" not in b[4] and "Datum" not in b[4]
        ]
        text_blocks.sort(key=lambda b: (round(b[1], 1), b[0]))
        w = page.rect.width

        for i, img in enumerate(page_images):
            y_start = img["bbox"].y0 - 20
            y_end = page_images[i + 1]["bbox"].y0 - 20 if i + 1 < len(page_images) else page.rect.height - 20

            filename = f"typ_{item_counter:02d}.{img['ext']}"
            image_data.append((filename, img["bytes"]))

            desc_lines = []
            qty = "1"
            for b in text_blocks:
                b_center_y = (b[1] + b[3]) / 2
                if not (y_start <= b_center_y <= y_end):
                    continue

                txt = b[4].strip()
                if txt in ("Popis", "Množství", str(item_counter)):
                    continue

                if b[0] > w * 0.80 and re.match(r"^\d+$", txt):
                    qty = txt
                else:
                    for line in txt.splitlines():
                        line = line.strip()
                        if line and line != str(item_counter):
                            desc_lines.append(line)

            kod_nazev = desc_lines[0] if len(desc_lines) > 0 else ""
            vyrobce = desc_lines[1] if len(desc_lines) > 1 else ""
            spec_radky = desc_lines[2:] if len(desc_lines) > 2 else []
            specifikace_raw = " | ".join(spec_radky)

            rozmer_mm = extrahuj_rozmer_mm(specifikace_raw)
            spec_ciste = vycisti_specifikaci(spec_radky)
            specifikace_cz = preloz_text(" | ".join(spec_ciste))
            nazev_typovky = sestav_nazev_typovky(kod_nazev, vyrobce, specifikace_raw)

            items.append({
                "Cislo": item_counter,
                "Nazev_Typovky": nazev_typovky,
                "Kod_Nazev": kod_nazev,
                "Vyrobce_Kolekce": vyrobce,
                "Rozmer": rozmer_mm,
                "Specifikace": specifikace_cz,
                "Mnozstvi": qty,
                "@obrazek": filename
            })
            item_counter += 1

    # Vytvoření CSV v paměti (UTF-16 s tabulátorem pro InDesign)
    fieldnames = ["Cislo", "Nazev_Typovky", "Kod_Nazev", "Vyrobce_Kolekce", "Rozmer", "Specifikace", "Mnozstvi", "@obrazek"]
    csv_buffer = io.StringIO()
    writer = csv.DictWriter(csv_buffer, fieldnames=fieldnames, delimiter="\t")
    writer.writeheader()
    writer.writerows(items)
    csv_bytes = csv_buffer.getvalue().encode("utf-16")

    # Zabalení do ZIPu v paměti (vše v jedné ploché složce)
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data_pro_indesign.csv", csv_bytes)
        for fn, img_b in image_data:
            zf.writestr(fn, img_b)

    return zip_buffer.getvalue(), items

# --- 4. ROZHRANÍ PRO UŽIVATELE ---
uploaded_file = st.file_uploader("Vyber PDF soubor z pConu", type=["pdf"])

if uploaded_file is not None:
    if st.button("Zpracovat PDF a připravit ZIP", type="primary"):
        with st.spinner("Zpracovávám PDF, vytahuji obrázky a překládám popisky..."):
            zip_bytes, items = zpracuj_pdf(uploaded_file.read())

        st.success(f"Hotovo! Zpracováno **{len(items)} položek**.")
        st.download_button(
            label="📥 Stáhnout typovky_vystup.zip",
            data=zip_bytes,
            file_name="typovky_vystup.zip",
            mime="application/zip",
        )

        # Malý náhled tabulky pro kontrolu
        with st.expander("Zobrazit náhled vyextrahovaných dat"):
            st.dataframe(items, use_container_width=True)