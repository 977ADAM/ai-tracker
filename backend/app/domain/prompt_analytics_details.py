"""Detailed prompt analytics, using historical snapshots rather than live settings."""
from collections import Counter, defaultdict
from statistics import mean

from app.domain.analytics import competitor_key, ratio
from app.domain.answer_metrics import ModelRowValue, source_counts
from app.domain.matching import mentions_phrase
from app.domain.prompt_analytics import (
    _rounded,
    _weighted,
    metrics,
    observation,
    selected,
)
from app.domain.search import SearchDocument, first_matching_result, result_url_host
from app.domain.seo_answer import answer_from_dict, normalize_source_url
from app.domain.site_fetch import canonical_host

SENTIMENTS = ('positive', 'neutral', 'negative', 'unknown')


def _sentiment(rows):
    counts = dict.fromkeys(SENTIMENTS, 0)
    for obs, raw in rows:
        if obs.mentioned:
            label = (raw.get('sentiment') or {}).get('label') if raw.get('sentiment_status') == 'completed' else None
            counts[label if label in SENTIMENTS else 'unknown'] += 1
    known = sum(counts[k] for k in SENTIMENTS[:-1])
    return dict(**counts, positive_sentiment=ratio(counts['positive'], known))


def details(model_rows, search_rows, sample):
    rows = [(obs, raw) for raw in model_rows if selected(obs := observation(raw), sample)]
    by_prompt, by_group, by_model = defaultdict(list), defaultdict(list), defaultdict(list)
    rivals, sources, pages = defaultdict(list), defaultdict(Counter), defaultdict(Counter)
    for obs, raw in rows:
        p = raw['snapshot']['project']
        query = p['queries'][0]
        by_prompt[(obs.prompt_id, obs.revision, query['text'], obs.group or 'Без группы', obs.category)].append((obs, raw))
        by_group[obs.group or 'Без группы'].append((obs, raw))
        by_model[obs.model_key].append((obs, raw))
        if not obs.success:
            continue
        answer = answer_from_dict(raw['evidence'])
        # Only answers for which this competitor was actually configured count.
        seen = set()
        for rival in p.get('competitors', []):
            key = competitor_key(rival['brand'], rival['site_url'])
            if key not in seen:
                seen.add(key)
                rivals[key].append((obs, rival, mentions_phrase(answer.text, rival['brand'])))
        host = canonical_host(p['site_url'])
        include_subdomains = p.get('include_subdomains', True)
        value = ModelRowValue(obs.connection_id, 0, 'found', answer.text, seo_answer=answer)
        external = source_counts([value], host, include_subdomains, limit=None)
        domains = {source['domain'] for source in external}
        for source in external:
            sources[source['domain']].update(answers=source['answers'], citations=source['citations'])
        seen_pages = set()
        for citation in answer.citations:
            url = normalize_source_url(citation.url)
            if url is not None and canonical_host(url) in domains:
                pages[url]['citations'] += 1
                if url not in seen_pages:
                    pages[url]['answers'] += 1
                    seen_pages.add(url)

    def aggregate(items):
        return dict(**metrics([obs for obs, _ in items]), sentiment=_sentiment(items))

    prompts = [dict(prompt_id=k[0], revision=k[1], text=k[2], group=k[3], category=k[4], **aggregate(v))
               for k, v in sorted(by_prompt.items(), key=lambda item: (item[0][0], item[0][1]))]
    competitors = []
    for _, items in sorted(rivals.items()):
        observations = [obs for obs, _, _ in items]
        mentions = {id(obs): hit for obs, _, hit in items}
        label = items[-1][1]
        rival_visibility = _weighted(observations, lambda obs, mentions=mentions: mentions[id(obs)])
        own_visibility = _weighted(observations, lambda obs: obs.mentioned)
        competitors.append({'brand': label['brand'], 'site_url': label['site_url'],
                                'successful_answers': len(items), 'brand_mentions': sum(mentions.values()),
                                'visibility': _rounded(rival_visibility), 'raw_visibility': ratio(sum(mentions.values()), len(items)),
                                'competitive_gap_pp': _rounded((own_visibility-rival_visibility)*100)})

    def ranked(counts, field):
        return [dict(**{field: key}, **value) for key, value in sorted(counts.items(), key=lambda item: (
            -item[1]['answers'], -item[1]['citations'], item[0]))]

    return {'metrics': metrics([obs for obs, _ in rows]), 'sentiment': _sentiment(rows), 'prompts': prompts,
                'groups': [dict(group=k, **aggregate(v)) for k, v in sorted(by_group.items())],
                'models': [dict(model_key=k, name=v[-1][0].name, model=v[-1][0].model,
                             connection_id=v[-1][0].connection_id, **aggregate(v)) for k, v in sorted(by_model.items())],
                'competitors': competitors, 'sources': ranked(sources, 'domain'), 'pages': ranked(pages, 'url'),
                'search': search_details(search_rows, sample),
                'warnings': (['search_ignores_model_filters'] if sample.model_filtered else [])
                + (['legacy_measurement_date_used'] if any(obs.legacy for obs, _ in rows)
                   or any(r['legacy_imported'] for r in search_rows) else [])}


def search_details(rows, sample):
    """Search is independent of model connections; group by historical region/depth/scope."""
    totals = defaultdict(list)
    for raw in rows:
        p = raw['snapshot']['project']
        query = p['queries'][0]
        group = query.get('group') or 'Без группы'
        if ((sample.group is not None and group != sample.group)
                or (sample.groups and group not in sample.groups)
                or (sample.category is not None and query.get('category') != sample.category)):
            continue
        depth = p.get('yandex_depth', 10)
        region = p.get('yandex_region')
        success = raw['status'] == 'success'
        docs = tuple(SearchDocument(**d) for d in raw['documents']) if success else ()
        seen = set()
        for own, site in [(True, p), *((False, c) for c in p.get('competitors', []))]:
            if not site['site_url']:
                continue
            host = canonical_host(site['site_url'])
            subdomains = p.get('include_subdomains', True) if own else True
            key = (own, *competitor_key(site['brand'], site['site_url']), region, depth, subdomains, raw['search_key'])
            if key in seen:
                continue
            seen.add(key)
            match = first_matching_result(host, docs, depth) if subdomains else next(
                ((i, d.url) for i, d in enumerate(docs[:depth], 1) if result_url_host(d.url) and canonical_host(d.url) == host), None)
            totals[key].append((site, success, match[0] if match else None))
    result = []
    for key, values in sorted(totals.items(), key=lambda item: str(item[0])):
        site = values[-1][0]
        good = sum(success for _, success, _ in values)
        positions = [pos for _, _, pos in values if pos is not None]
        result.append({'brand': site['brand'], 'site_url': site['site_url'], 'is_project_site': key[0],
                           'region': key[3], 'depth': key[4], 'include_subdomains': key[5], 'search_key': key[6],
                           'terminal_results': len(values), 'successful': good, 'found': len(positions),
                           'visibility': ratio(len(positions), good), 'average_position': _rounded(mean(positions)) if positions else None})
    return result
