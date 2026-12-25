"""
Ricerca di Wagtail, con i numeri dopo un trattino ("covid-19", "28-2010", "IMG-2023").

La libreria divide sui trattini le parole cercate, PostgreSQL invece registra "-19" come un
pezzo solo: senza questa correzione "covid-19" non trova la pagina che lo contiene.
"""
from django.contrib.postgres.search import SearchQuery
from django.db import connection
from modelsearch.query import PlainText
from wagtail.search.backends.database import SearchBackend as DefaultSearchBackend


def _postgres_backend(params):
    # Il modulo di PostgreSQL non si può importare con SQLite
    from modelsearch.backends.database.postgres import postgres
    from modelsearch.backends.database.postgres.query import Lexeme

    class HyphenMixin:
        """Vale anche la parola così com'è scritta, oltre ai suoi pezzi."""

        def build_tsquery_content(self, query, config=None, invert=False):
            content = super().build_tsquery_content(query, config=config, invert=invert)
            if invert or not content or not isinstance(query, PlainText) or '-' not in query.query_string:
                return content

            *words, last = query.query_string.split()
            whole = Lexeme(last, prefix=self.LAST_TERM_IS_PREFIX)
            for word in words:
                whole = whole & Lexeme(word) if query.operator == 'and' else whole | Lexeme(word)
            return content | SearchQuery(whole, search_type='raw', config=config)

    class QueryCompiler(HyphenMixin, postgres.PostgresSearchQueryCompiler):
        pass

    class AutocompleteQueryCompiler(HyphenMixin, postgres.PostgresAutocompleteQueryCompiler):
        pass

    class Backend(postgres.PostgresSearchBackend):
        query_compiler_class = QueryCompiler
        autocomplete_query_compiler_class = AutocompleteQueryCompiler

    return Backend(params)


def SearchBackend(params):
    return (_postgres_backend if connection.vendor == 'postgresql' else DefaultSearchBackend)(params)
