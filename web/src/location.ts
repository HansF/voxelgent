// Keep each city's assets and geographical settings together.
const params = new URLSearchParams(location.search);
// ?area=centre loads the 2 km historic-centre build (public/ghent-centre) instead of the default map
const ghentData = params.get('area') === 'centre' ? 'ghent-centre' : 'ghent';
export const locationConfig = params.get('city') === 'warsaw'
  ? { id: 'warsaw', name: 'Warsaw', data: 'data', lat: 52.23, lon: 21.01, measuredEffects: true }
  : { id: 'ghent', name: 'Ghent', data: ghentData, lat: 51.0536, lon: 3.7249, measuredEffects: false };

// every data file carries the deploy's commit, so a browser never mixes a new meta.json (palette) with tiles it cached
// from an earlier deploy: the tile workers' fetches skip a hard refresh, and mismatched palette ids paint the city wrong
const build = import.meta.env.VITE_BUILD as string | undefined;
export const dataUrl = (path: string) => path.startsWith('data/')
  ? `${locationConfig.data}/${path.slice(5)}${build ? `?v=${build.slice(0, 12)}` : ''}` : path;
