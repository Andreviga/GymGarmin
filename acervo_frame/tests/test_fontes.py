"""Cada fonte testada isoladamente com respostas no formato real das APIs."""
import logging

from fontes import Contexto, artic, cleveland, met, rijksmuseum, wikimedia
from tests.falso_http import HTTPFalso


def ctx(http, cfg=None, limite=10):
    return Contexto(http=http, cfg=cfg or {}, limite=limite, log=logging.getLogger("t"))


def test_artic_filtra_destaques_formato_e_monta_iiif():
    def busca(url, params):
        assert params["query[term][is_public_domain]"] == "true"
        if params["page"] > 1:
            return {"data": [], "pagination": {"total_pages": 1}}
        return {"pagination": {"total_pages": 1}, "data": [
            {"id": 1, "title": "Paris Street; Rainy Day", "artist_title": "Gustave Caillebotte",
             "date_display": "1877", "image_id": "abc", "is_boosted": True, "is_public_domain": True,
             "thumbnail": {"width": 4000, "height": 2900}, "classification_title": "painting",
             "subject_titles": ["cityscapes"], "term_titles": ["umbrella"], "style_titles": []},
            {"id": 2, "title": "Retrato", "is_boosted": True, "image_id": "x", "is_public_domain": True,
             "thumbnail": {"width": 2000, "height": 3000}, "classification_title": "painting"},
            {"id": 3, "title": "Comum", "is_boosted": False, "image_id": "y", "is_public_domain": True,
             "thumbnail": {"width": 4000, "height": 2000}, "classification_title": "painting"},
        ]}
    http = HTTPFalso({artic.API: busca})
    obras = list(artic.listar_destaques(ctx(http, {"consultas": ["painting"]})))
    assert [o.id for o in obras] == ["1"]
    o = obras[0]
    assert o.url_imagem == ["https://www.artic.edu/iiif/2/abc/full/3000,/0/default.jpg"]
    assert "AIC-User-Agent" in http.chamadas[0][2] and "umbrella" in o.tags


def test_met_usa_objects_descarta_vertical_antes_de_baixar():
    lista = {"objectIDs": [10, 11, 12, 13]}
    base = {"isPublicDomain": True, "isHighlight": True, "primaryImage": "https://img/x.jpg",
            "classification": "Paintings", "title": "T", "artistDisplayName": "A",
            "objectDate": "1880", "tags": [{"term": "Landscapes"}]}
    objs = {
        10: {**base, "objectID": 10, "measurements": [{"elementName": "Overall",
             "elementMeasurements": {"Height": 50, "Width": 80}}]},
        11: {**base, "objectID": 11, "measurements": [{"elementName": "Overall",
             "elementMeasurements": {"Height": 90, "Width": 60}}]},     # vertical
        12: {**base, "objectID": 12, "isHighlight": False},
        13: {**base, "objectID": 13, "classification": "Ceramics"},
    }
    rotas = {f"{met.API}/objects": lista}
    for i, o in objs.items():
        rotas[f"{met.API}/objects/{i}"] = o
    http = HTTPFalso(rotas)
    obras = list(met.listar_destaques(ctx(http, {"departamentos": [11], "workers": 2})))
    assert [o.id for o in obras] == ["10"]
    assert abs(obras[0].proporcao - 1.6) < 0.01
    assert not any("/search" in c[0] for c in http.chamadas)   # /search responde 410
    assert not any(c[0] == "https://img/x.jpg" for c in http.chamadas)  # nada baixado


def test_cleveland_le_print_e_cc0():
    def busca(url, params):
        if params["skip"] > 0:
            return {"info": {"total": 2}, "data": []}
        return {"info": {"total": 2}, "data": [
            {"id": 7, "title": "Twilight in the Wilderness", "creation_date": "1860",
             "share_license_status": "CC0", "is_highlight": True, "type": "Painting",
             "creators": [{"description": "Frederic Edwin Church (American, 1826–1900)"}],
             "culture": ["United States"], "url": "https://clevelandart.org/art/1965.233",
             "images": {"print": {"url": "https://cdn/p.jpg", "width": "3400", "height": "2120"},
                        "web": {"url": "https://cdn/w.jpg", "width": "1263", "height": "788"}}},
            {"id": 8, "title": "Com copyright", "share_license_status": "Copyrighted",
             "images": {"print": {"url": "https://cdn/c.jpg", "width": "3400", "height": "2000"}}},
        ]}
    obras = list(cleveland.listar_destaques(ctx(HTTPFalso({cleveland.API: busca}),
                                                {"tipos": ["Painting"]})))
    assert len(obras) == 1 and obras[0].artista == "Frederic Edwin Church"
    assert obras[0].url_imagem == ["https://cdn/p.jpg"] and obras[0].destaque


def test_rijksmuseum_linked_art():
    obj = {
        "id": "https://id.rijksmuseum.nl/200100988",
        "identified_by": [
            {"type": "Identifier", "content": "SK-A-1505"},
            {"type": "Name", "content": "Gezicht op Delft",
             "language": [{"id": "http://vocab.getty.edu/aat/300388256"}]},
            {"type": "Name", "content": "View of Delft",
             "language": [{"id": "http://vocab.getty.edu/aat/300388277"}]}],
        "produced_by": {"part": [{"carried_out_by": [{"notation": [
            {"@language": "en", "@value": "Johannes Vermeer"}],
            "equivalent": [{"id": "http://www.wikidata.org/entity/Q41264"}]}],
            "timespan": [{"identified_by": [{"content": "c. 1660"}]}]}]},
        "dimension": [
            {"value": "96.5", "classified_as": [{"notation": [{"@language": "en", "@value": "height"}]}]},
            {"value": "115.7", "classified_as": [{"notation": [{"@language": "en", "@value": "width"}]}]}],
        "subject_of": [{"digitally_carried_by": [{
            "access_point": [{"id": "https://iiif.micr.io/abc/full/max/0/default.jpg"}],
            "referred_to_by": [{"_label": "Public Domain",
                                "content": "https://creativecommons.org/publicdomain/mark/1.0/"}]}]}],
    }
    o = rijksmuseum._converter(obj)
    assert o.titulo == "View of Delft" and o.artista == "Johannes Vermeer"
    assert o.ano == "c. 1660" and o.wikidata_artista == "Q41264"
    assert abs(o.proporcao - 115.7 / 96.5) < 0.01
    assert o.link.endswith("SK-A-1505")
    sem_licenca = dict(obj, subject_of=[{"digitally_carried_by": [{
        "access_point": [{"id": "https://iiif.micr.io/x/full/max/0/default.jpg"}]}]}])
    assert rijksmuseum._converter(sem_licenca) is None


def test_wikimedia_confere_licenca_e_limpa_metadados():
    pagina = lambda pid, lic, w=4000, h=2600: {
        "pageid": pid, "title": f"File:Quadro {pid}.jpg",
        "globalusage": [{"ns": "0"}] * 6,
        "imageinfo": [{"width": w, "height": h, "url": "https://up/o.jpg",
                       "thumburl": "https://up/t.jpg", "descriptionurl": "https://c/x",
                       "extmetadata": {
                           "LicenseShortName": {"value": lic},
                           "License": {"value": "pd" if lic == "Public domain" else "cc-by-sa-4.0"},
                           "ObjectName": {"value": 'Lagoa title QS:P1476,en:"Rodrigo de Freitas Lagoon"'},
                           "Artist": {"value": '<a href="x">Nicola Antonio Facchinetti</a>'},
                           "DateTimeOriginal": {"value": "1884 date QS:P571,+1884-00-00T00:00:00Z/9"}}}]}
    resp = {"query": {"pages": [pagina(1, "Public domain"), pagina(2, "CC BY-SA 4.0"),
                                pagina(3, "Public domain", 1500, 1000)]}}
    http = HTTPFalso({wikimedia.API: resp})
    obras = list(wikimedia.listar_destaques(ctx(http, {"categorias": [
        {"nome": "Landscape paintings of Brazil", "origem": "Brazil"}]})))
    assert [o.id for o in obras] == ["1"]
    o = obras[0]
    assert o.titulo == "Rodrigo de Freitas Lagoon" and o.ano == "1884"
    assert o.artista == "Nicola Antonio Facchinetti" and o.origem == "Brazil"
    assert o.url_imagem[0] == "https://up/t.jpg" and o.destaque
    assert 'deepcat:"Landscape paintings of Brazil"' in http.chamadas[0][1]["gsrsearch"]
