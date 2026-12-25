"""
Template tags per SEO e Schema.org JSON-LD.
"""
import re
from django import template
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe
from django.utils.text import Truncator
from wagtail.images.shortcuts import get_rendition_or_not_found
import html
import json
import base64

register = template.Library()


# ═══════════════════════════════════════════════════════════════════════════
# COLORI BRAND
# ═══════════════════════════════════════════════════════════════════════════

def _get_brand_colors():
    """Colori di Impostazioni Studio; senza database valgono i default del modello."""
    from sld_project.models import SiteSettings
    return SiteSettings.get_current().get_brand_colors()


@register.simple_tag(takes_context=True)
def tailwind_brand_config(context):
    """
    Genera la configurazione Tailwind con i colori dal database.
    
    Uso nel template:
    <script>
        tailwind.config = {
            theme: {
                extend: {
                    colors: {% tailwind_brand_config %},
                    fontFamily: {
                        'sans': ['Inter', 'system-ui', 'sans-serif'],
                    }
                }
            }
        }
    </script>
    """
    return mark_safe(json.dumps(_get_brand_colors()))


@register.simple_tag(takes_context=True)
def brand_css_variables(context):
    """
    Genera le CSS custom properties per i colori brand.
    Da usare in un tag <style> nel <head>.
    
    Uso nel template:
    <style>
        :root {
            {% brand_css_variables %}
        }
    </style>
    
    Genera:
        --brand-black: ...;
        --brand-accent: ...;
    """
    colors = _get_brand_colors()
    css_vars = []
    for name, value in colors.items():
        css_vars.append(f"--{name}: {value};")
    return mark_safe("\n            ".join(css_vars))


@register.simple_tag(takes_context=True)
def brand_accent_color(context):
    """
    Ritorna il colore accent per uso inline (es: style="background-color: {% brand_accent_color %};")
    """
    return _get_brand_colors()['brand-accent']


@register.filter
def b64encode(value):
    """Codifica una stringa in base64 per offuscare email dallo spam."""
    if not value:
        return ''
    return base64.b64encode(str(value).encode('utf-8')).decode('utf-8')


# ═══════════════════════════════════════════════════════════════════════════
# RSS FEED
# ═══════════════════════════════════════════════════════════════════════════

@register.simple_tag
def get_rss_feed_url():
    """
    Ritorna l'URL del feed RSS se ArticleIndexPage esiste.
    Uso nel template: {% get_rss_feed_url as rss_url %}
    """
    try:
        from articles.models import ArticleIndexPage
        page = ArticleIndexPage.objects.live().first()
        return f"{page.url}feed/" if page else ""
    except Exception:
        return ""


@register.filter
def format_accent_apostrophe(value, color_class="text-brand-accent"):
    """
    Formatta un testo colorando l'apostrofo con una classe CSS.
    Es: "D'ONOFRIO" -> "D<span class='text-brand-accent'>'</span>ONOFRIO"
    """
    if not value:
        return ''
    # Cerca apostrofo (sia ' che ')
    formatted = re.sub(
        r"(['''])",
        f'<span class="{color_class}">\\1</span>',
        str(value)
    )
    return mark_safe(formatted)


@register.simple_tag(takes_context=True)
def render_footer_studio_name(context):
    """
    Renderizza il nome dello studio nel footer con formattazione speciale.
    Usa i campi hero_txt_studio, hero_txt_legale e hero_txt_accent dalla HomePage.
    Output: <span class="text-brand-gray-on-dark">STUDIO<br/>LEGALE</span><br/>
            <span class="text-brand-white">D</span><span class="text-brand-accent-on-dark">'</span><span class="text-brand-white">ONOFRIO</span>
    """
    try:
        from home.models import HomePage
        home = HomePage.objects.live().first()
        if not home:
            return mark_safe('STUDIO LEGALE')
        
        # Prendi i valori dai campi
        txt_studio = home.hero_txt_studio or "STUDIO"
        txt_legale = home.hero_txt_legale or "LEGALE"
        txt_accent = home.hero_txt_accent or ""
        
        # Formatta STUDIO e LEGALE come righe separate in grigio
        studio_html = f'<span class="text-brand-gray-on-dark">{txt_studio.upper()}<br/>{txt_legale.upper()}</span>'
        
        # Formatta il cognome con apostrofo colorato
        if txt_accent:
            # Trova l'apostrofo e colora
            accent_html = re.sub(
                r"(['''])",
                '</span><span class="text-brand-accent-on-dark">\\1</span><span class="text-brand-white">',
                txt_accent.upper()
            )
            accent_html = f'<span class="text-brand-white">{accent_html}</span>'
            return mark_safe(f'{studio_html}<br/>{accent_html}')
        
        return mark_safe(studio_html)
    except Exception:
        return mark_safe('STUDIO LEGALE')


@register.simple_tag(takes_context=True)
def get_logo_url(context):
    """URL assoluto del logo caricato in Impostazioni Studio, vuoto se manca."""
    from sld_project.models import SiteSettings

    request = context.get('request')
    logo = SiteSettings.get_current().logo
    if not request or not logo:
        return ''
    return request.build_absolute_uri(logo.file.url)


# Gli stessi caratteri di json_script: un </script> in un campo chiuderebbe il tag
_JSON_SCRIPT_ESCAPES = {ord('<'): '\\u003C', ord('>'): '\\u003E', ord('&'): '\\u0026'}


def _filled(data):
    """Solo i campi compilati: un dato mancante si omette, non si inventa."""
    return {key: value for key, value in data.items() if value}


def _get_address(studio):
    """Indirizzo per Schema.org, vuoto se in Impostazioni Studio non c'è."""
    address = _filled({
        "streetAddress": studio.address,
        "addressLocality": studio.city,
        "addressRegion": studio.province,
        "postalCode": studio.cap,
    })
    if not address:
        return {}
    return {"@type": "PostalAddress", **address, "addressCountry": "IT"}


def _get_geo(studio):
    """Coordinate per Schema.org, vuote se mancano o non sono valide."""
    try:
        lat, lng = float(studio.maps_lat), float(studio.maps_lng)
    except ValueError:
        return {}
    # Falso anche per "nan", che non è JSON valido
    if not (abs(lat) <= 90 and abs(lng) <= 180):
        return {}
    return {"@type": "GeoCoordinates", "latitude": lat, "longitude": lng}


@register.simple_tag(takes_context=True)
def schema_org_jsonld(context):
    """Genera Schema.org JSON-LD per SEO."""
    from sld_project.models import SiteSettings

    request = context.get('request')
    page = context.get('page')

    if not request:
        return ''

    studio = SiteSettings.get_current()
    site_url = request.build_absolute_uri('/').rstrip('/')
    page_url = request.build_absolute_uri()

    # Costruisci lista sameAs dai social disponibili
    same_as = [url for url in (studio.facebook_url, studio.x_url, studio.linkedin_url) if url]

    description = f"{studio.studio_name} specializzato in diritto penale, famiglia e successioni, cittadinanza italiana e altre aree di attività."
    if studio.city:
        description += f" Ufficio a {studio.city}."

    employee = {}
    if studio.lawyer_name:
        employee = _filled({
            "@type": "Person",
            "name": studio.lawyer_name.replace('Avv. ', ''),
            "jobTitle": "Avvocato",
            "email": studio.email,
            "telephone": studio.phone
        })

    # Schema base - Organization + LegalService
    logo_url = get_logo_url(context)
    address = _get_address(studio)
    schema_data = {
        "@context": "https://schema.org",
        "@graph": [
            _filled({
                "@type": "LegalService",
                "@id": f"{site_url}/#legalservice",
                "name": studio.studio_name,
                "description": description,
                "url": site_url,
                "logo": logo_url,
                "image": logo_url,
                "email": studio.email,
                "telephone": studio.phone,
                "priceRange": "€€",
                "address": address,
                "areaServed": [
                    {"@type": area_type, "name": name}
                    for area_type, name in (
                        ("City", studio.city),
                        ("AdministrativeArea", studio.province),
                    )
                    if name
                ],
                "knowsAbout": _get_knows_about(),
                "employee": employee,
                "location": [
                    {
                        **_filled({
                            "@type": "Place",
                            "@id": f"{site_url}/#office",
                            "name": " - ".join(filter(None, [studio.studio_name, studio.city])),
                            "address": address,
                            "geo": _get_geo(studio),
                            "telephone": studio.phone,
                        }),
                        "openingHoursSpecification": _get_opening_hours()
                    },
                ],
                "sameAs": same_as
            }),
            {
                "@type": "WebPage",
                "@id": page_url,
                "url": page_url,
                "name": (page.seo_title if hasattr(page, 'seo_title') and page.seo_title else page.title) if page else studio.studio_name,
                "description": (page.search_description if hasattr(page, 'search_description') and page.search_description else f"{studio.studio_name} {studio.lawyer_name}".strip()) if page else " - ".join(filter(None, [studio.studio_name, studio.city])),
                "isPartOf": {
                    "@type": "WebSite",
                    "@id": f"{site_url}/#website",
                    "url": site_url,
                    "name": studio.studio_name,
                    "publisher": {
                        "@id": f"{site_url}/#legalservice"
                    }
                }
            }
        ]
    }

    # Aggiungi breadcrumb se non è homepage e se page esiste
    if page and hasattr(page, 'url_path') and page.url_path != '/home/':
        breadcrumbs = _get_breadcrumbs(page, site_url)
        if breadcrumbs:
            schema_data["@graph"].append(breadcrumbs)
    
    return _jsonld_script(schema_data)


@register.simple_tag(takes_context=True)
def article_jsonld(context):
    """Dati strutturati di un articolo. Lo studio è già descritto da schema_org_jsonld."""
    from sld_project.models import SiteSettings

    request = context.get('request')
    page = context.get('page')
    if not request or not page:
        return ''

    studio = SiteSettings.get_current()
    author = (page.owner.get_full_name() if page.owner else '') or studio.lawyer_name
    image = page.cover_image or studio.default_social_image
    logo_url = get_logo_url(context)

    return _jsonld_script(_filled({
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": page.title,
        "description": page.subtitle or page.search_description or page.title,
        "image": image and request.build_absolute_uri(
            get_rendition_or_not_found(image, 'fill-1200x630').url),
        "datePublished": _iso(page.first_published_at),
        "dateModified": _iso(page.last_published_at or page.first_published_at),
        "author": {
            "@type": "Person" if author else "Organization",
            "name": author or studio.studio_name,
        },
        "publisher": _filled({
            "@type": "Organization",
            "name": studio.studio_name,
            "logo": logo_url and {"@type": "ImageObject", "url": logo_url},
        }),
        "mainEntityOfPage": {"@type": "WebPage", "@id": request.build_absolute_uri()},
    }))


@register.simple_tag(takes_context=True)
def article_index_jsonld(context):
    """Dati strutturati dell'elenco degli articoli."""
    from sld_project.models import SiteSettings

    request = context.get('request')
    page = context.get('page')
    if not request or not page:
        return ''

    studio = SiteSettings.get_current()
    articles = context.get('articles') or []
    intro = Truncator(html.unescape(strip_tags(page.intro))).words(30)

    return _jsonld_script(_filled({
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": page.title,
        "description": intro or "Articoli e approfondimenti legali a cura dello Studio",
        "url": request.build_absolute_uri(),
        "publisher": _filled({
            "@type": "LegalService",
            "name": studio.studio_name,
            "address": _get_address(studio),
        }),
        "mainEntity": articles and {
            "@type": "ItemList",
            "numberOfItems": len(articles),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": position,
                    "url": request.build_absolute_uri(article.get_url(request)),
                    "name": article.title,
                }
                for position, article in enumerate(articles, 1)
            ],
        },
    }))


def _jsonld_script(data):
    content = json.dumps(data, ensure_ascii=False, indent=2).translate(_JSON_SCRIPT_ESCAPES)
    return mark_safe(f'<script type="application/ld+json">{content}</script>')


def _iso(moment):
    """Data e ora locali in formato ISO, vuote se l'articolo non è ancora pubblicato."""
    return timezone.localtime(moment).isoformat() if moment else ''


def _get_knows_about():
    """Recupera le aree di attività per il campo knowsAbout."""
    try:
        from services.models import ServiceArea
        areas = ServiceArea.objects.all().order_by('order', 'name')
        if areas.exists():
            return [area.name for area in areas]
    except Exception:
        pass
    
    # Fallback se non ci sono aree
    return [
        "Diritto Penale",
        "Famiglia e Successioni", 
        "Contratti",
        "Recupero Crediti"
    ]


def _get_opening_hours():
    """Recupera orari di apertura da AvailabilityRule."""
    try:
        from booking.models import AvailabilityRule
        
        rules = AvailabilityRule.objects.filter(is_active=True).order_by('weekday', 'start_time')
        
        # Mappa giorni della settimana per Schema.org
        day_mapping = {
            0: 'Monday',
            1: 'Tuesday',
            2: 'Wednesday',
            3: 'Thursday',
            4: 'Friday',
            5: 'Saturday',
            6: 'Sunday'
        }
        
        opening_hours = []
        current_days = []
        current_times = None
        
        for rule in rules:
            day_name = day_mapping.get(rule.weekday)
            times = f"{rule.start_time.strftime('%H:%M')}:{rule.end_time.strftime('%H:%M')}"
            
            if current_times == times:
                current_days.append(day_name)
            else:
                if current_days and current_times:
                    opens, closes = current_times.split(':')[:2], current_times.split(':')[2:]
                    opening_hours.append({
                        "@type": "OpeningHoursSpecification",
                        "dayOfWeek": current_days if len(current_days) > 1 else current_days[0],
                        "opens": f"{opens[0]}:{opens[1]}",
                        "closes": f"{closes[0]}:{closes[1]}"
                    })
                current_days = [day_name]
                current_times = times
        
        # Aggiungi l'ultimo gruppo
        if current_days and current_times:
            opens, closes = current_times.split(':')[:2], current_times.split(':')[2:]
            opening_hours.append({
                "@type": "OpeningHoursSpecification",
                "dayOfWeek": current_days if len(current_days) > 1 else current_days[0],
                "opens": f"{opens[0]}:{opens[1]}",
                "closes": f"{closes[0]}:{closes[1]}"
            })
        
        return opening_hours if opening_hours else []
    except Exception:
        # Fallback se non ci sono regole
        return []


def _get_breadcrumbs(page, site_url):
    """Genera breadcrumb list per Schema.org."""
    ancestors = page.get_ancestors(inclusive=True).live().public().specific()
    
    if len(ancestors) <= 1:
        return None
    
    items = []
    for i, ancestor in enumerate(ancestors, 1):
        # Salta Root
        if ancestor.depth == 1:
            continue
        
        items.append({
            "@type": "ListItem",
            "position": i,
            "name": ancestor.title,
            "item": site_url + ancestor.url
        })
    
    if not items:
        return None
    
    return {
        "@type": "BreadcrumbList",
        "itemListElement": items
    }
