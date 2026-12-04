import math
import re
from collections import Counter

FIELDS = {'name': 3.0, 'category': 1.5, 'description': 2.0, 'content': 1.0}
STOP_WORDS = set('a an the and or of to in on for with is are was be can could would should i we you me my our it this that do does how what where when why find information about please tell explain show document documents'.split())
SYNONYMS = {
    'db': ['database'], 'databases': ['database'],
    'schema': ['database', 'tables'], 'indexes': ['index'],
    'indexing': ['index'], 'backups': ['backup'],
    'restore': ['recovery'], 'passwords': ['password'],
    'login': ['authentication'], 'permissions': ['authorization'],
    'slow': ['performance'], 'caching': ['cache'],
}


def tokenize(text):
    return re.findall(r'[a-z0-9]+', text.lower())


def query_terms(query, natural_language=False):
    terms = list(dict.fromkeys(t for t in tokenize(query) if len(t) > 1 and t not in STOP_WORDS))
    expanded = {}
    if natural_language:
        for term in terms:
            for synonym in SYNONYMS.get(term, []):
                if synonym not in terms:
                    expanded[synonym] = term
    return terms, expanded


def rank(documents, query, natural_language=False, limit=10):
    terms, expanded = query_terms(query, natural_language)
    weighted_terms = {term: 1.0 for term in terms}
    weighted_terms.update({term: 0.6 for term in expanded})
    if not documents or not weighted_terms:
        return [], terms, expanded

    tokens = [{field: Counter(tokenize(doc[field])) for field in FIELDS} for doc in documents]
    lengths = [{field: sum(row[field].values()) for field in FIELDS} for row in tokens]
    averages = {field: sum(row[field] for row in lengths) / len(documents) or 1 for field in FIELDS}
    frequencies = {term: sum(any(term in row[field] for field in FIELDS) for row in tokens) for term in weighted_terms}
    results = []
    for doc, row, size in zip(documents, tokens, lengths):
        score = 0.0
        matches = {}
        for term, query_weight in weighted_terms.items():
            if not frequencies[term]:
                continue
            idf = math.log(1 + (len(documents) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
            for field, field_weight in FIELDS.items():
                tf = row[field][term]
                if not tf:
                    continue
                # BM25 length normalization prevents long documents winning by repetition alone.
                denominator = tf + 1.2 * (0.25 + 0.75 * size[field] / averages[field])
                score += query_weight * field_weight * idf * tf * 2.2 / denominator
                matches.setdefault(term, []).append(field)
        if not matches:
            continue
        coverage = sum(term in matches for term in terms) / max(1, len(terms))
        score *= 0.7 + 0.3 * coverage
        explanation = [f"'{term}' matched {', '.join(fields)}" + (f" (related to '{expanded[term]}')" if term in expanded else '') for term, fields in matches.items()]
        # Prefer a snippet around the first content match, rather than always its opening.
        content = doc['content']
        hit = next((m for m in re.finditer(r'[a-z0-9]+', content.lower()) if m.group() in matches), None)
        start = max(0, hit.start() - 65) if hit else 0
        snippet = ('…' if start else '') + content[start:start + 220] + ('…' if len(content) > start + 220 else '')
        results.append({key: doc[key] for key in ('id', 'name', 'category', 'description')} | {
            'score': round(score, 4), 'matched_terms': list(matches), 'explanation': explanation, 'snippet': snippet,
        })
    results.sort(key=lambda result: (-result['score'], result['id']))
    return results[:limit], terms, expanded
