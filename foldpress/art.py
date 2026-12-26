from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer

LOGO = str(Path(__file__).with_name("icon.svg"))
PATHS = {
    "bolt": "M14 2 4 14h7l-1 8 10-12h-7z",
    "chip": "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
    "more": "M5 12h.1M12 12h.1M19 12h.1",
    "add": "M12 5v14M5 12h14",
    "folder": "M3 6a2 2 0 012-2h5l2 3h7a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2zM3 10h18",
    "clean": "M4 6h16M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6m4-6v6",
    "compress": "M3 3l7 7m-6 0h6V4m11 17-7-7m6 0h-6v6",
    "tune": "M4 7h5m4 0h7M4 17h9m4 0h3M9 4v6m8 4v6",
    "pause": "M8 5v14M16 5v14",
    "play": "M6 4v16l13-8Z",
    "stop": "M5 5h14v14H5z",
    "image": "M4 4h16v16H4zM4 17l5-6 4 4 2-2 5 5M14 8h1v1h-1z",
    "video": "M3 6h12v12H3zM15 10l6-3v10l-6-3z",
    "gif": "M4 4h16v16H4zM10 8l6 4-6 4z",
    "pdf": "M6 3h8l5 5v13H6zM13 3v6h6M9 13h7m-7 4h5",
    "epub": "M4 5q4-2 8 1 4-3 8-1v14q-4-2-8 1-4-3-8-1zM12 6v14",
    "queue": "M8 5h12M8 12h12M8 19h12M3 5h1M3 12h1M3 19h1",
    "info": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5M12 7v.4",
    "done": "M4 12l5 5L20 6",
    "lock": "M12 3l8 3v6q0 5-8 9-8-4-8-9V6ZM8 12l3 3 5-6",
    "reset": "M4 10a8 8 0 1 1 1 7M4 4v6h6",
}


def drawing(svg, width, height):
    px = QPixmap(width * 2, height * 2)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    QSvgRenderer(svg.encode()).render(painter, QRectF(0, 0, width * 2, height * 2))
    painter.end()
    px.setDevicePixelRatio(2)
    return px


def icon(key, color="#315950", box=None):
    d = PATHS[key]
    pad = '<rect width="32" height="32" rx="8" fill="' + box + '"/>' if box else ""
    view = "32 32" if box else "24 24"
    trans = "translate(6 6) scale(.83)" if box else "translate(0 0)"
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view}">{pad}<path transform="{trans}" d="{d}" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    return QIcon(drawing(svg, 32, 32))


def thumbnail(data, *, compact=False, height=235):
    pix = QPixmap()
    pix.loadFromData(data, "PNG")
    if compact:
        pix = pix.scaled(
            120,
            80,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        pix = pix.copy((pix.width() - 120) // 2, (pix.height() - 80) // 2, 120, 80)
    else:
        pix = pix.scaled(
            840,
            height * 2,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    tile = QPixmap(pix.size())
    tile.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tile)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    radius = 12 if compact else 26
    clip.addRoundedRect(QRectF(pix.rect()), radius, radius)
    painter.setClipPath(clip)
    painter.drawPixmap(0, 0, pix)
    painter.end()
    tile.setDevicePixelRatio(2)
    return tile


def tray():
    return drawing(
        """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 272 166">
        <defs>
          <linearGradient id="sky" x1="0%" y1="0%" x2="0%" y2="100%">
            <stop stop-color="#87bdf4"/><stop offset=".64" stop-color="#ecf5ff"/><stop offset="1" stop-color="#fff5d6"/>
          </linearGradient>
          <linearGradient id="pine" x1="0%" y1="0%" x2="25%" y2="100%">
            <stop stop-color="#54c1a8"/><stop offset=".6" stop-color="#18856d"/><stop offset="1" stop-color="#0d5e58"/>
          </linearGradient>
          <linearGradient id="paper" x1="0%" y1="0%" x2="25%" y2="100%">
            <stop stop-color="#ffffff"/><stop offset="1" stop-color="#fff5e8"/>
          </linearGradient>
          <linearGradient id="film" x1="0%" y1="0%" x2="65%" y2="100%">
            <stop stop-color="#98ead3"/><stop offset=".42" stop-color="#26b794"/><stop offset="1" stop-color="#066158"/>
          </linearGradient>
          <linearGradient id="light" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop stop-color="white" stop-opacity=".7"/><stop offset="1" stop-color="white" stop-opacity="0"/>
          </linearGradient>
          <radialGradient id="shadow">
            <stop stop-color="#193c3b" stop-opacity=".17"/><stop offset="1" stop-color="#193c3b" stop-opacity="0"/>
          </radialGradient>
        </defs>
        <ellipse cx="136" cy="145" rx="109" ry="14" fill="url(#shadow)"/>
        <g transform="rotate(15 188 88)">
          <rect x="156" y="31" width="79" height="103" rx="10" fill="#583d26" opacity=".05"/>
          <path d="M164 26h44l24 24v69q0 10-10 10h-58q-10 0-10-10V36q0-10 10-10Z" fill="url(#paper)" stroke="#eadac7"/>
          <path d="M208 26v16q0 8 8 8h16" fill="#ffcb99"/>
          <path d="M168 65h49m-49 10h43m-43 10h49m-49 10h30" fill="none" stroke="#ed965b" stroke-width="4.2" stroke-linecap="round"/>
        </g>
        <g transform="rotate(-15 84 87)">
          <rect x="32" y="40" width="103" height="94" rx="11" fill="#123d3b" opacity=".07"/>
          <rect x="34" y="36" width="102" height="93" rx="10" fill="white" stroke="#d5e1e9"/>
          <rect x="40" y="42" width="90" height="73" rx="6" fill="url(#sky)"/>
          <circle cx="61" cy="61" r="9" fill="#fff3b4"/>
          <path d="M40 88 66 78 79 85 101 65 130 87V110H40Z" fill="#83b9c6"/>
          <path d="M40 86Q61 81 84 101L130 90V110Q130 115 125 115H45Q40 115 40 110Z" fill="url(#pine)"/>
          <path d="M40 105Q63 103 83 91T130 84V110Q130 115 125 115H45Q40 115 40 110Z" fill="#2d8578"/>
        </g>
        <g transform="rotate(-2 137 83)">
          <rect x="87" y="22" width="103" height="123" rx="17" fill="#062d2f" opacity=".06"/>
          <rect x="89" y="20" width="99" height="122" rx="16" fill="#052623" opacity=".12"/>
          <rect x="88" y="15" width="98" height="123" rx="15" fill="white" stroke="#dceae6" stroke-width="1.5"/>
          <rect x="94" y="21" width="86" height="111" rx="10" fill="url(#film)"/>
          <path d="M94 105C119 65 146 99 180 47V122Q180 132 170 132H104Q94 132 94 122Z" fill="#024c48" opacity=".22"/>
          <path d="M94 71Q126 32 180 45V31Q180 21 170 21H104Q94 21 94 31Z" fill="url(#light)" opacity=".45"/>
          <circle cx="137" cy="75" r="24" fill="white" opacity=".23" stroke="white" stroke-width="1.5"/>
          <path d="M131 65Q131 62 134 64L149 73Q152 75 149 77L134 86Q131 88 131 85Z" fill="white"/>
          <path d="M108 116h58" stroke="#fff" stroke-width="3" opacity=".38" stroke-linecap="round"/>
          <path d="M108 116h21" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
          <circle cx="129" cy="116" r="3.5" fill="#fff"/>
        </g>
        </svg>""",
        232,
        142,
    )
