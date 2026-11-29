import { request } from './client.js';

export const api = {
  signIn: data => request('/auth/login', { method: 'POST', body: data }),
  profile: () => request('/profile'),
  datasets: () => request('/datasets'),
  dataset: id => request('/datasets/' + id),
  upload: data => request('/datasets', { method: 'POST', body: data }),
  runs: () => request('/runs'),
  additionSummaries: () => request('/additions'),
  run: id => request('/runs/' + id),
  submit: data => request('/runs', { method: 'POST', body: data }),
  review: (id, data) => request('/runs/' + id + '/review', { method: 'POST', body: data }),
  additions: id => request('/runs/' + id + '/additions'),
  setQuota: (id, minutes) => request('/runs/' + id + '/additions/quota', { method: 'PUT', body: { minutes } }),
  confirmAdditions: (id, data) => request('/runs/' + id + '/additions', { method: 'POST', body: data }),
  reviews: () => request('/reviews'),
  audit: () => request('/audit'),
  download: path => request(path, { download: true }),
};
