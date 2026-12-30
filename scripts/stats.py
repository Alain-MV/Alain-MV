#!/usr/bin/env python3
"""Genera assets/stats.svg con las estadísticas públicas de GitHub.

Uso: GITHUB_TOKEN=... python3 scripts/stats.py
Solo usa la biblioteca estándar. Lo ejecuta .github/workflows/stats.yml.
"""
import base64
import json
import math
import os
import textwrap
import urllib.request
from html import escape

USUARIO = "Alain-MV"
SALIDA = "assets/stats.svg"
MOSTRAR_RANGO = True
# Se ignoran al elegir el lenguaje principal de cada repositorio.
LENGUAJES_IGNORADOS = {"HTML", "CSS", "SCSS", "Makefile", "Dockerfile"}
MESES = "Ene Feb Mar Abr May Jun Jul Ago Sep Oct Nov Dic".split()

CONSULTA = """
query($login: String!) {
  user(login: $login) {
    name login bio company location
    avatarUrl(size: 160)
    followers { totalCount }
    following { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    repositoriesContributedTo(contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
      nodes { stargazerCount }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestReviewContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date weekday contributionCount contributionLevel } }
      }
      commitContributionsByRepository(maxRepositories: 100) {
        contributions { totalCount }
        repository {
          languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { nodes { name color } }
        }
      }
    }
  }
}
"""

ICONOS = {  # Trazos sobre una cuadrícula de 24x24
    "repo": "M5 4h14v16H7a2 2 0 0 1-2-2zM5 18a2 2 0 0 1 2-2h12M9 8h6",
    "personas": "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M2 21a7 7 0 0 1 14 0M16 3.5a4 4 0 0 1 0 7M18.5 14.5A7 7 0 0 1 22 21",
    "siguiendo": "M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M3 21a7 7 0 0 1 11-5.7M15 19l2.5 2.5L22 17",
    "empresa": "M5 21V3h14v18M3 21h18M9 7h2M13 7h2M9 11h2M13 11h2M10 21v-5h4v5",
    "lugar": "M12 21s7-6.5 7-11.5a7 7 0 0 0-14 0C5 14.500 12 21 12 21zM12 12a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5",
    "estrella": "M12 3l2.700 5.700 6.300.800-4.600 4.300 1.200 6.200L12 17l-5.600 3 1.200-6.200L3 9.500l6.300-.800z",
    "commit": "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8M2 12h6M16 12h6",
    "pr": "M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6M18 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6M6 9v6M18 15V9a3 3 0 0 0-3-3h-3",
    "issue": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M12 7.500v5M12 16v.500",
    "caja": "M12 3l8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9",
}

NIVELES = {
    "NONE": "#2a3038",
    "FIRST_QUARTILE": "#1d3fae",
    "SECOND_QUARTILE": "#2f6feb",
    "THIRD_QUARTILE": "#6ba1fb",
    "FOURTH_QUARTILE": "#b6d0ff",
}


def descargar():
    peticion = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": CONSULTA, "variables": {"login": USUARIO}}).encode(),
        headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]},
    )
    with urllib.request.urlopen(peticion, timeout=60) as r:
        cuerpo = json.load(r)
    if cuerpo.get("errors"):
        raise SystemExit(f"Error de GraphQL: {cuerpo['errors']}")
    usuario = cuerpo["data"]["user"]
    with urllib.request.urlopen(usuario["avatarUrl"], timeout=60) as r:
        tipo = r.headers.get_content_type()
        usuario["avatar"] = f"data:{tipo};base64," + base64.b64encode(r.read()).decode()
    return usuario


def rachas(dias):
    """Racha actual y más larga. Hoy sin contribuciones no rompe la actual."""
    larga = corrida = 0
    for d in dias:
        corrida = corrida + 1 if d["contributionCount"] else 0
        larga = max(larga, corrida)
    pasados = dias if dias[-1]["contributionCount"] else dias[:-1]
    actual = 0
    for d in reversed(pasados):
        if not d["contributionCount"]:
            break
        actual += 1
    return actual, larga


def rango(commits, prs, issues, revisiones, estrellas, seguidores):
    """Misma fórmula que github-readme-stats. Devuelve (letra, avance 0-1)."""
    expo = lambda x: 1 - 2 ** -x
    logn = lambda x: x / (1 + x)
    avance = (
        2 * expo(commits / 250) + 3 * expo(prs / 50) + expo(issues / 25)
        + expo(revisiones / 2) + 4 * logn(estrellas / 50) + logn(seguidores / 10)
    ) / 12
    percentil = (1 - avance) * 100
    escala = [(1, "S"), (12.5, "A+"), (25, "A"), (37.5, "A-"), (50, "B+"),
              (62.5, "B"), (75, "B-"), (87.5, "C+"), (100, "C")]
    return next(letra for tope, letra in escala if percentil <= tope), avance


def lenguajes(repos):
    """Commits del último año por lenguaje principal del repositorio."""
    total = {}
    for r in repos:
        nodos = [n for n in r["repository"]["languages"]["nodes"]
                 if n["name"] not in LENGUAJES_IGNORADOS]
        if nodos:
            nombre, color = nodos[0]["name"], nodos[0]["color"] or "#8b949e"
            previo = total.get(nombre, (0, color))[0]
            total[nombre] = (previo + r["contributions"]["totalCount"], color)
    return sorted(((n, c, col) for n, (c, col) in total.items()), key=lambda x: -x[1])[:5]


def texto(x, y, contenido, tam=16, peso=400, color="#e6edf3", ancla="start"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{tam}" font-weight="{peso}" '
            f'fill="{color}" text-anchor="{ancla}">{escape(str(contenido))}</text>')


def icono(nombre, x, y, tam=20, color="#e6edf3"):
    return (f'<path d="{ICONOS[nombre]}" transform="translate({x:.1f} {y:.1f}) scale({tam / 24:.3f})" '
            f'fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>')


GRIS = "#9aa4b0"
AZUL = "#2f81f7"


def perfil(u):
    s = ['<clipPath id="av"><circle cx="105" cy="112" r="64"/></clipPath>',
         f'<image href="{u["avatar"]}" x="41" y="48" width="128" height="128" clip-path="url(#av)"/>',
         '<circle cx="105" cy="112" r="64" fill="none" stroke="#30363d" stroke-width="2"/>']
    lineas = [("t", u["name"] or u["login"], 25, 700, "#fff"), ("t", "@" + u["login"], 16, 400, GRIS)]
    lineas += [("t", l, 16, 400, GRIS) for l in textwrap.wrap(u["bio"] or "", 28)[:2]]
    lineas += [(i, v, 16, 500, "#e6edf3") for i, v in (("empresa", u["company"]), ("lugar", u["location"])) if v]
    y = 112 - (len(lineas) - 1) * 12.5 + 5
    for tipo, valor, tam, peso, color in lineas:
        if tipo == "t":
            s.append(texto(195, y, valor, tam, peso, color))
        else:
            s += [icono(tipo, 195, y - 14, 17), texto(220, y, valor, tam, peso, color)]
        y += 25
    return s


def contadores(u, total, actual, larga):
    s = []
    for x, ic, n, etiqueta in ((95, "repo", u["repositories"]["totalCount"], "Repos"),
                               (235, "personas", u["followers"]["totalCount"], "Seguidores"),
                               (375, "siguiendo", u["following"]["totalCount"], "Siguiendo")):
        s += [icono(ic, x - 11, 222, 22), texto(x, 274, n, 26, 700, "#fff", "middle"),
              texto(x, 297, etiqueta, 16, 400, GRIS, "middle")]
    largo = 2 * math.pi * 33
    s += [texto(95, 385, total, 32, 700, "#fff", "middle"),
          texto(235, 383, actual, 28, 700, "#fff", "middle"),
          texto(375, 385, larga, 32, 700, "#fff", "middle"),
          f'<circle cx="235" cy="373" r="33" fill="none" stroke="{AZUL}" stroke-width="5" stroke-linecap="round" '
          f'stroke-dasharray="{largo * .84:.1f} {largo:.1f}" transform="rotate(-61 235 373)"/>',
          f'<path d="M235 325c1 6 9 9 9 17a9 9 0 0 1-18 0c0-4 2-6 4-8 0 2 1 3 2 3 2-3 1-8 3-12z" fill="{AZUL}"/>',
          '<path d="M165 350v52M305 350v52" stroke="#3a424c" stroke-width="1.5"/>']
    for x, etiqueta in ((95, "Contribuciones"), (235, "Racha actual"), (375, "Racha mayor")):
        s.append(texto(x, 432, etiqueta, 16, 400, GRIS, "middle"))
    return s


def radar(valores):
    cx, cy, r = 235, 615, 100
    tope = math.log1p(max([v for _, v in valores] + [1]))
    punto = lambda i, f: (cx + r * f * math.sin(2 * math.pi * i / 5), cy - r * f * math.cos(2 * math.pi * i / 5))
    poli = lambda fs: " ".join("%.1f,%.1f" % punto(i, f) for i, f in enumerate(fs))
    s = [f'<polygon points="{poli([k / 4] * 5)}" fill="none" stroke="#4a535e" stroke-width="1"/>' for k in range(1, 5)]
    for i in range(5):
        x, y = punto(i, 1)
        s.append(f'<path d="M{cx} {cy}L{x:.1f} {y:.1f}" stroke="#4a535e"/>')
    # Escala logarítmica: los commits aplastarían el resto en escala lineal.
    s.append(f'<polygon points="{poli([math.log1p(v) / tope for _, v in valores])}" '
             f'fill="{AZUL}" fill-opacity=".28" stroke="#79b0ff" stroke-width="2.5" stroke-linejoin="round"/>')
    for (nombre, v), (x, y, ancla) in zip(valores, (
            (cx, cy - 128, "middle"), (cx + 106, cy - 42, "start"), (cx + 66, cy + 104, "start"),
            (cx - 66, cy + 104, "end"), (cx - 106, cy - 42, "end"))):
        s += [texto(x, y, nombre, 16, 400, GRIS, ancla), texto(x, y + 20, v, 16, 700, "#fff", ancla)]
    return s


def fecha(d):
    _, mes, dia = d.split("-")
    return f"{int(dia)} {MESES[int(mes) - 1].lower()}"


def grafica(dias):
    x0, x1, y0, y1 = 510, 1160, 68, 190
    tope = max(3, math.ceil(max(d["contributionCount"] for d in dias) / 3) * 3)
    s = [texto(835, 42, "Contribuciones de los últimos 31 días", 17, 600, "#fff", "middle")]
    for k in range(4):
        y = y1 - (y1 - y0) * k / 3
        s += [f'<path d="M{x0} {y:.1f}H{x1}" stroke="#3a424c" stroke-dasharray="{"none" if k == 0 else "5 5"}"/>',
              texto(x0 - 12, y + 5, tope * k // 3, 14, 400, GRIS, "end")]
    pts = [(x0 + (x1 - x0) * i / (len(dias) - 1), y1 - (y1 - y0) * d["contributionCount"] / tope)
           for i, d in enumerate(dias)]
    linea = "M%.1f %.1f" % pts[0]
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        m = (xa + xb) / 2
        linea += f"C{m:.1f} {ya:.1f} {m:.1f} {yb:.1f} {xb:.1f} {yb:.1f}"
    s += [f'<path d="{linea}L{x1} {y1}L{x0} {y1}Z" fill="url(#area)"/>',
          f'<path d="{linea}" fill="none" stroke="{AZUL}" stroke-width="3"/>']
    s += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#0d1117" stroke="#a5c8ff" stroke-width="1.5"/>' for x, y in pts]
    s += [texto(pts[i][0], y1 + 21, fecha(dias[i]["date"]), 14, 400, GRIS, "middle") for i in range(0, len(dias), 5)]
    return s


def calendario(semanas, total):
    x0, y0 = 510, 284
    paso = 650 / len(semanas)
    lado = paso - 2.2
    s = [texto(480, 246, f"{total} contribuciones en el último año", 19, 600, "#fff")]
    ultimo_mes, ultima_x = None, -99
    for i, semana in enumerate(semanas):
        x = x0 + i * paso
        mes = int(semana["contributionDays"][0]["date"][5:7])
        if mes != ultimo_mes:
            if x - ultima_x > 34 and x < 1140:
                s.append(texto(x, y0 - 9, MESES[mes - 1], 14, 400, GRIS))
                ultima_x = x
            ultimo_mes = mes
        for d in semana["contributionDays"]:
            s.append(f'<rect x="{x:.1f}" y="{y0 + d["weekday"] * paso:.1f}" width="{lado:.1f}" height="{lado:.1f}" '
                     f'rx="2" fill="{NIVELES[d["contributionLevel"]]}"/>')
    for fila, nombre in ((1, "L"), (3, "X"), (5, "V")):
        s.append(texto(x0 - 12, y0 + fila * paso + 10, nombre, 13, 400, GRIS, "end"))
    y = y0 + 7 * paso + 10
    s += [texto(1040, y + 10, "Menos", 14, 400, GRIS, "end"), texto(1160, y + 10, "Más", 14, 400, GRIS, "end")]
    s += [f'<rect x="{1048 + i * 15}" y="{y:.1f}" width="11" height="11" rx="2" fill="{c}"/>'
          for i, c in enumerate(NIVELES.values())]
    return s


def resumen(filas, letra, avance):
    s = [texto(480, 438, "Resumen de GitHub", 19, 600, "#fff")]
    for i, (ic, color, etiqueta, v) in enumerate(filas):
        y = 468 + i * 27
        s += [icono(ic, 480, y - 15, 18, color), texto(508, y, etiqueta, 16), texto(790, y, v, 16, 700, "#fff", "end")]
    if MOSTRAR_RANGO:
        largo = 2 * math.pi * 55
        s += ['<circle cx="1065" cy="508" r="55" fill="none" stroke="#30363d" stroke-width="11"/>',
              f'<circle cx="1065" cy="508" r="55" fill="none" stroke="#5b8def" stroke-width="11" stroke-linecap="round" '
              f'stroke-dasharray="{largo * avance:.1f} {largo:.1f}" transform="rotate(-90 1065 508)"/>',
              texto(1065, 519, letra, 32, 800, "#fff", "middle")]
    return s


def barras(datos):
    s = [texto(480, 622, "Lenguajes por commits del último año", 19, 600, "#fff")]
    total = sum(c for _, c, _ in datos) or 1
    for i, (nombre, c, color) in enumerate(datos):
        y = 640 + i * 24
        s += [texto(480, y + 12, nombre, 16),
              f'<rect x="590" y="{y}" width="515" height="14" rx="4" fill="#2a3038"/>',
              f'<rect x="590" y="{y}" width="{max(8, 515 * c / total):.1f}" height="14" rx="4" fill="{color}"/>',
              texto(1160, y + 12, f"{100 * c / total:.0f}%", 15, 600, "#fff", "end")]
    return s


def dibujar(u):
    c = u["contributionsCollection"]
    cal = c["contributionCalendar"]
    dias = [d for w in cal["weeks"] for d in w["contributionDays"]]
    actual, larga = rachas(dias)
    commits, revisiones = c["totalCommitContributions"], c["totalPullRequestReviewContributions"]
    prs, issues = u["pullRequests"]["totalCount"], u["issues"]["totalCount"]
    estrellas = sum(r["stargazerCount"] for r in u["repositories"]["nodes"])
    letra, avance = rango(commits, prs, issues, revisiones, estrellas, u["followers"]["totalCount"])
    partes = (
        perfil(u) + contadores(u, cal["totalContributions"], actual, larga)
        + radar([("Commits", commits), ("PRs", prs), ("Issues", issues), ("Revisiones", revisiones),
                 ("Repos", u["repositories"]["totalCount"])])
        + grafica(dias[-31:]) + calendario(cal["weeks"], cal["totalContributions"])
        + resumen([("estrella", "#e3b341", "Estrellas recibidas", estrellas),
                   ("commit", "#58a6ff", "Commits (último año)", commits),
                   ("pr", "#a371f7", "Pull requests", prs),
                   ("issue", "#f85149", "Issues", issues),
                   ("caja", "#3fb950", "Repos en los que contribuí", u["repositoriesContributedTo"]["totalCount"])],
                  letra, avance)
        + barras(lenguajes(c["commitContributionsByRepository"]))
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 780" width="1200" height="780" '
        'font-family="Inter,\'Segoe UI\',\'Helvetica Neue\',\'Noto Sans\',Ubuntu,Arial,sans-serif">'
        f'<title>Estadísticas de GitHub de {escape(u["login"])}</title>'
        '<defs><linearGradient id="fondo" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#0d1117"/>'
        '<stop offset="1" stop-color="#1b222b"/></linearGradient>'
        f'<linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="{AZUL}" stop-opacity=".4"/>'
        f'<stop offset="1" stop-color="{AZUL}" stop-opacity=".05"/></linearGradient></defs>'
        '<rect x="1" y="1" width="1198" height="778" rx="16" fill="url(#fondo)" stroke="#30363d" stroke-width="2"/>'
        + "\n".join(partes) + "</svg>\n"
    )


if __name__ == "__main__":
    svg = dibujar(descargar())
    with open(SALIDA, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"{SALIDA}: {len(svg)} bytes")
