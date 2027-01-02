"""PDF -> texte / tableaux / images -> embeddings -> PGVector."""
import io, pathlib
import fitz  # PyMuPDF
import ollama
from PIL import Image, ImageOps
from llama_index.core import Document, StorageContext, VectorStoreIndex
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import TextNode
import config as C
from cmms_db import cursor
from stores import embed_model, clip, text_store, clip_store

TABLES = ("data_text_chunks", "data_clip_images")


def _est_fond(dessin: dict, page) -> bool:
    """Rectangle simple couvrant presque toute la page (fond ou cadre, ex. export Google Docs) : pas un schéma."""
    items = dessin["items"]
    return len(items) == 1 and items[0][0] == "re" and abs(dessin["rect"] & page.rect) > 0.8 * abs(page.rect)


def parse_pdf(pdf_path: str):
    """Retourne (documents_texte, noeuds_tableaux, liste_images)."""
    pdf = pathlib.Path(pdf_path)
    out = pathlib.Path(C.IMG_DIR); out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    texts, tables, images = [], [], []
    for pno, page in enumerate(doc, 1):
        meta = {"source": pdf.name, "page": pno}
        t = page.get_text("text").strip()
        if t:
            texts.append(Document(text=t, metadata={**meta, "type": "text"}))
        for ti, tab in enumerate(page.find_tables().tables):
            md = tab.to_markdown()
            if md.strip():
                tables.append(TextNode(text=md, metadata={**meta, "type": "table", "table_id": ti}))
        # 1) images raster intégrées
        for ii, img in enumerate(page.get_images(full=True)):
            pix = fitz.Pixmap(doc, img[0])
            if pix.n - pix.alpha >= 4:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            if pix.width < 100 or pix.height < 100:
                continue
            p = out / f"{pdf.stem}_p{pno}_img{ii}.png"; pix.save(p)
            images.append({**meta, "image_path": str(p)})
        # 2) figures vectorielles (schémas, ex. architecture du Transformer)
        dessins = [d for d in page.get_drawings() if not _est_fond(d, page)]
        for di, bbox in enumerate(page.cluster_drawings(drawings=dessins) if dessins else []):
            if bbox.width > 120 and bbox.height > 120:
                p = out / f"{pdf.stem}_p{pno}_fig{di}.png"
                page.get_pixmap(clip=bbox, dpi=150).save(p)
                images.append({**meta, "image_path": str(p)})
    return texts, tables, images


def _reduire(path: str, cote: int = 1000) -> bytes:
    """Image redressée et réduite : une photo de téléphone dépasserait le contexte du modèle de vision."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    im.thumbnail((cote, cote))
    tampon = io.BytesIO()
    im.save(tampon, "PNG")
    return tampon.getvalue()


def _vlm(prompt: str, path: str, garder: str | int = "30s") -> str:
    r = ollama.chat(
        model=C.VLM_MODEL,
        messages=[{"role": "user", "content": prompt, "images": [_reduire(path)]}],
        options={"num_ctx": 2048, "num_predict": 400, "temperature": 0},  # contexte réduit = moins de RAM
        keep_alive=garder,  # par défaut, Ollama le garde 5 min : avec le LLM, la mémoire d'un PC de 16 Go sature
    )
    return r["message"]["content"].strip()


def caption(path: str) -> str:
    try:
        return _vlm("Décris précisément cette figure technique (composants, "
                    "flèches, étiquettes, valeurs lisibles) en 3-5 phrases.", path)
    except Exception as e:  # ex. mémoire insuffisante : on n'interrompt pas l'indexation
        print(f"[caption] échec pour {path}: {e}")
        return "Figure sans description automatique."


def _derniers_ids() -> dict[str, int]:
    """Plus grand id de chaque table existante, pour distinguer l'ancienne version de la nouvelle."""
    ids = {}
    with cursor() as cur:
        for t in TABLES:
            cur.execute("SELECT to_regclass(%s) AS t", (t,))
            if cur.fetchone()["t"]:
                cur.execute(f"SELECT coalesce(max(id), 0) AS n FROM {t}")
                ids[t] = cur.fetchone()["n"]
    return ids


def _supprimer_ancienne_version(source: str, ids: dict[str, int]) -> None:
    with cursor() as cur:
        for t, n in ids.items():
            cur.execute(f"DELETE FROM {t} WHERE metadata_->>'source' = %s AND id <= %s", (source, n))


def ingest_pdf(pdf_path: str, progress=lambda msg: None):
    """Indexe un PDF. Un document du même nom déjà indexé est remplacé, une fois la nouvelle version enregistrée."""
    embed_model()
    progress("Extraction du PDF…")
    texts, tables, images = parse_pdf(pdf_path)
    avant = _derniers_ids()

    progress(f"Indexation de {len(texts)} pages et {len(tables)} tableaux…")
    chunks = SentenceSplitter(chunk_size=512, chunk_overlap=64).get_nodes_from_documents(texts)
    ctx = StorageContext.from_defaults(vector_store=text_store())
    VectorStoreIndex(chunks + tables, storage_context=ctx, show_progress=True)

    progress(f"Traitement de {len(images)} images (CLIP + légendes)…")
    model, caption_nodes, clip_nodes = clip(), [], []
    for im in images:
        cap = caption(im["image_path"])
        vec = model.encode(Image.open(im["image_path"]).convert("RGB")).tolist()
        meta = {**im, "type": "image", "caption": cap}
        clip_nodes.append(TextNode(text=cap, embedding=vec, metadata=meta))
        caption_nodes.append(TextNode(text=f"[Figure page {im['page']}] {cap}", metadata=meta))
    if clip_nodes:
        clip_store().add(clip_nodes)
        VectorStoreIndex(caption_nodes, storage_context=ctx)  # légendes interrogeables en texte
    _supprimer_ancienne_version(pathlib.Path(pdf_path).name, avant)
    progress("Indexation terminée.")
    return {"pages": len(texts), "tables": len(tables), "images": len(images)}


def describe_photo(path: str) -> str:
    """Décrit une photo fournie par le technicien (ex. panneau de commande)."""
    return _vlm("Photo d'un équipement industriel. Réponds en français, en 4 lignes courtes, sans répétition :\n"
                "Identifiant : le repère ou le nom écrit sur l'équipement, sinon « non visible ».\n"
                "Voyants : pour chacun, couleur exacte (vert, orange, rouge...), étiquette, et allumé (vif, lumineux) "
                "ou éteint (sombre).\n"
                "Affichage : texte et valeurs lus sur les écrans.\n"
                "Anomalies : fuite, casse ou usure visible, sinon « aucune visible ».\n"
                "N'invente rien et n'interprète pas.", path, garder=0)