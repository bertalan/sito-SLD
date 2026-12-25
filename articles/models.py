"""
Sistema articoli/blog collegato alle aree di attività.
Segue i pattern Wagtail: Page models, Snippets, ParentalManyToManyField.
"""
from django.db import models
from django.http import HttpResponse
from django.utils.html import strip_tags
from django.utils.feedgenerator import Rss201rev2Feed, Enclosure
from wagtail.models import Page
from wagtail.fields import RichTextField
from wagtail.admin.panels import FieldPanel, MultiFieldPanel
from wagtail.contrib.routable_page.models import RoutablePageMixin, route
from wagtail.snippets.models import register_snippet
from wagtail.search import index
from modelcluster.fields import ParentalManyToManyField
from services.models import WRITING_ADVICE, ServiceArea


# ═══════════════════════════════════════════════════════════════════════════
# CATEGORIE ARTICOLI (Snippet)
# ═══════════════════════════════════════════════════════════════════════════

@register_snippet
class ArticleCategory(models.Model):
    """Categoria articolo: News, Pareri, Guide."""
    
    name = models.CharField("Nome", max_length=50)
    slug = models.SlugField(unique=True)
    icon = models.CharField(
        "Icona", 
        max_length=50, 
        default="file-text",
        help_text="Icona Lucide (es: newspaper, message-square, book-open)"
    )
    order = models.PositiveIntegerField("Ordine", default=0)
    
    panels = [
        FieldPanel('name'),
        FieldPanel('slug'),
        FieldPanel('icon'),
        FieldPanel('order'),
    ]
    
    class Meta:
        verbose_name = "Categoria articolo"
        verbose_name_plural = "Categorie articoli"
        ordering = ['order', 'name']
    
    def __str__(self):
        return self.name


# ═══════════════════════════════════════════════════════════════════════════
# PAGINA INDICE ARTICOLI
# ═══════════════════════════════════════════════════════════════════════════

class ArticleIndexPage(RoutablePageMixin, Page):
    """Pagina indice degli articoli con RSS feed."""
    
    intro = RichTextField("Introduzione", blank=True)
    
    content_panels = Page.content_panels + [
        FieldPanel('intro'),
    ]
    
    subpage_types = ['articles.ArticlePage']
    max_count = 1  # Solo una pagina indice
    
    class Meta:
        verbose_name = "Pagina Indice Articoli"
    
    def get_context(self, request):
        context = super().get_context(request)
        
        # Filtro per categoria
        category_slug = request.GET.get('categoria')
        articles = ArticlePage.objects.live().child_of(self).order_by('-first_published_at')
        
        if category_slug:
            articles = articles.filter(category__slug=category_slug)
        
        context['articles'] = articles
        context['categories'] = ArticleCategory.objects.all()
        context['current_category'] = category_slug
        return context
    
    @route(r'^feed/$', name='feed')
    def article_feed(self, request):
        """RSS Feed degli articoli con metadati completi."""
        from sld_project.models import SiteSettings
        
        site = self.get_site()
        site_name = site.site_name if site else "Studio Legale"
        
        # Ottieni SiteSettings per fallback autore
        try:
            settings = SiteSettings.get_current()
            default_author = settings.lawyer_name or site_name
            default_email = settings.email or ""
            studio_name = settings.studio_name or site_name
        except Exception:
            default_author = site_name
            default_email = ""
            studio_name = site_name
        
        # URL base per link
        protocol = 'https' if request.is_secure() else 'http'
        base_url = f"{protocol}://{request.get_host()}"
        feed_url = f"{base_url}{self.url}feed/"
        
        feed = Rss201rev2Feed(
            title=f"{site_name} - {self.title}",
            link=self.full_url,
            description=f"Ultimi aggiornamenti da {self.title}",
            language="it",
            author_name=default_author,
            author_email=default_email,
            author_link=base_url,
            feed_url=feed_url,
            feed_copyright=f"© 2026 {studio_name}",
        )
        
        # Tutti gli articoli pubblicati (senza limite)
        for article in ArticlePage.objects.live().child_of(self).order_by('-first_published_at'):
            # Author: owner se ha nome, altrimenti fallback a SiteSettings
            author_name = ""
            if article.owner:
                author_name = article.owner.get_full_name()
            if not author_name:
                author_name = default_author
            
            # Categoria
            categories = []
            if article.category:
                categories = [article.category.name]
            
            # Immagine copertina come enclosure
            enclosures = []
            if article.cover_image:
                try:
                    img_url = f"{base_url}{article.cover_image.file.url}"
                    enclosures = [Enclosure(img_url, str(article.cover_image.file.size), 'image/jpeg')]
                except Exception:
                    pass
            
            feed.add_item(
                title=article.title,
                link=article.full_url,
                description=article.subtitle or article.search_description or "",
                pubdate=article.first_published_at,
                updateddate=article.last_published_at,
                author_name=author_name,
                author_email=default_email,
                author_link=base_url,
                unique_id=article.full_url,
                unique_id_is_permalink=True,
                categories=categories,
                enclosures=enclosures,
            )
        
        response = HttpResponse(content_type='application/rss+xml; charset=utf-8')
        feed.write(response, 'utf-8')
        return response


# ═══════════════════════════════════════════════════════════════════════════
# PAGINA SINGOLO ARTICOLO
# ═══════════════════════════════════════════════════════════════════════════

class ArticlePage(Page):
    """Singolo articolo del blog legale."""
    
    # Categoria
    category = models.ForeignKey(
        ArticleCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        verbose_name="Categoria"
    )
    
    # Aree di attività collegate (ManyToMany via Wagtail)
    service_areas = ParentalManyToManyField(
        ServiceArea,
        blank=True,
        related_name='articles',
        verbose_name="Aree di attività"
    )
    
    # Contenuto
    subtitle = models.CharField(
        "Sottotitolo", 
        max_length=300, 
        blank=True,
        help_text="Breve descrizione per SEO e anteprime"
    )
    body = RichTextField("Contenuto")
    
    # Immagine di copertina (opzionale)
    cover_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name="Immagine copertina"
    )
    
    # Metadata
    reading_time = models.PositiveIntegerField(
        "Tempo di lettura (min)", 
        default=1,
        help_text="Calcolato automaticamente al salvataggio"
    )
    
    # Pannelli admin
    content_panels = Page.content_panels + [
        MultiFieldPanel([
            FieldPanel('category'),
            FieldPanel('service_areas'),
        ], heading="Classificazione"),
        FieldPanel('subtitle'),
        FieldPanel('cover_image', help_text=(
            "Il testo alternativo è la descrizione dell'immagine (menu Immagini). "
            "Se manca, nell'articolo si legge il titolo della pagina.")),
        FieldPanel('body', help_text=WRITING_ADVICE),
    ]
    
    promote_panels = Page.promote_panels + [
        FieldPanel('reading_time', read_only=True),
    ]
    
    # Indicizzazione ricerca con boost per ranking
    # title (ereditato da Page) ha boost default, qui aggiungiamo i nostri campi
    # Boost: titolo > sottotitolo > categoria > body
    search_fields = Page.search_fields + [
        index.SearchField('subtitle', boost=5),
        index.SearchField('body', boost=1),
        index.FilterField('category'),
    ]
    
    parent_page_types = ['articles.ArticleIndexPage']
    
    class Meta:
        verbose_name = "Articolo"
        verbose_name_plural = "Articoli"
    
    def save(self, *args, **kwargs):
        # Calcola tempo di lettura (200 parole/minuto)
        if self.body:
            word_count = len(strip_tags(self.body).split())
            self.reading_time = max(1, round(word_count / 200))
        super().save(*args, **kwargs)
    
    def get_context(self, request):
        context = super().get_context(request)
        
        # Articoli correlati (stessa categoria o area di pratica)
        related = ArticlePage.objects.live().exclude(pk=self.pk)
        
        if self.service_areas.exists():
            related = related.filter(service_areas__in=self.service_areas.all()).distinct()
        elif self.category:
            related = related.filter(category=self.category)
        
        context['related_articles'] = related[:3]
        return context


# ═══════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

def get_articles_for_service_area(service_area, limit=6):
    """Ottiene gli articoli collegati a un'area di pratica."""
    return ArticlePage.objects.live().filter(
        service_areas=service_area
    ).order_by('-first_published_at')[:limit]
