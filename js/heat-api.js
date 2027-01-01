// Opt-in heat queries. Keep ordinary single-day JSON requests independent of heat data.
const HeatApi = (() => {
  const params = new URLSearchParams(location.search);
  const requested = ['days', 'sort', 'min_heat', 'top_k'].some(key => params.has(key));

  function number(key, min, max, integer = true) {
    if (!params.has(key)) return null;
    const raw = params.get(key).trim();
    const value = Number(raw);
    if (!raw || !Number.isFinite(value) || value < min || value > max || (integer && !Number.isInteger(value))) {
      throw new Error(`Invalid ${key}`);
    }
    return value;
  }

  async function fetchFile(path) {
    const response = await fetch(DATA_CONFIG.getDataUrl(path), { signal: AbortSignal.timeout(20000) });
    if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
    return response;
  }

  function withSignals(paper, info) {
    return { ...paper, heat: info?.heat || null, links: info?.links || null,
      topics: info?.topics || [], matchReason: null };
  }

  async function load(days) {
    if (days !== null) {
      const data = await (await fetchFile('heat/trending.json')).json();
      if (days > data.window_days) throw new Error(`Only ${data.window_days} days are indexed`);
      const anchor = data.today || data.updated_at.slice(0, 10);
      const cutoff = new Date(anchor + 'T00:00:00Z');
      cutoff.setUTCDate(cutoff.getUTCDate() - days + 1);
      const start = cutoff.toISOString().slice(0, 10);
      const papers = [];
      for (const info of data.papers) {
        if (info.date < start || info.date > anchor) continue;
        const parsed = parseJsonlData(JSON.stringify(info.paper), info.date);
        for (const paper of Object.values(parsed).flat()) papers.push(withSignals(paper, info));
      }
      return { papers, updated_at: data.updated_at };
    }

    // Without days, include all papers from the newest file, even those without a repository.
    await fetchAvailableDates();
    const date = availableDates[0];
    if (!date) throw new Error('No paper dates available');
    const [file, index] = await Promise.all([
      fetchFile(`data/${date}_AI_enhanced_${selectLanguageForDate(date)}.jsonl`),
      fetchFile('heat/latest.json').then(response => response.json())
    ]);
    const parsed = parseJsonlData(await file.text(), date);
    const papers = getPapersByCategory(parsed, 'all').map(p => withSignals(p, index.papers[p.id]));
    return { papers, updated_at: index.updated_at };
  }

  async function run() {
    const category = getUrlCategory() || getJsonParam() || 'all';
    urlAuthorParam = getUrlAuthor();
    urlKeywordsParam = getUrlKeywords();
    try {
      const days = number('days', 1, 30);
      const top_k = number('top_k', 1, Number.MAX_SAFE_INTEGER);
      const min_heat = number('min_heat', 0, 100, false);
      const sort = (params.get('sort') || 'heat').toLowerCase();
      if (!['heat', 'rising', 'smart', 'default'].includes(sort)) throw new Error('Invalid sort');
      let { papers, updated_at } = await load(days);
      if (category !== 'all') papers = papers.filter(p => p.category.includes(category));
      if (urlKeywordsParam?.length || urlAuthorParam?.length) {
        papers = matchPapersByKeywordsOrAuthor(papers, urlKeywordsParam, urlAuthorParam).filter(p => p.isMatched);
      }
      if (min_heat !== null) papers = papers.filter(p => (p.heat?.score || 0) >= min_heat);
      // API requests have no private browser preferences, so Smart ranks the filtered set by heat.
      if (sort !== 'default') papers.sort((a, b) => Heat.compare(a.heat, b.heat, sort));
      if (top_k !== null) papers = papers.slice(0, top_k);
      outputJsonData(papers, category, { sort, days, min_heat, top_k, updated_at });
    } catch (error) {
      outputJsonData([], category, { error: error.message });
    }
  }

  return { requested, run };
})();
