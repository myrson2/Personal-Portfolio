import { render, screen } from '@testing-library/react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import React from 'react';
import AboutSection, { formatStatCount } from '../components/About/AboutSection';
import { fetchGitHubOverview } from '../services/api';

describe('formatStatCount helper', () => {
  it('returns em-dash for null, undefined, or NaN', () => {
    expect(formatStatCount(null)).toBe('—');
    expect(formatStatCount(undefined)).toBe('—');
    expect(formatStatCount(NaN)).toBe('—');
    expect(formatStatCount('invalid')).toBe('—');
  });

  it('formats exact counts below 10,000 with locale grouping', () => {
    expect(formatStatCount(0)).toBe('0');
    expect(formatStatCount(40)).toBe('40');
    expect(formatStatCount(370)).toBe('370');
    expect(formatStatCount(1420)).toBe('1,420');
    expect(formatStatCount(9999)).toBe('9,999');
  });

  it('formats counts at or above 10,000 as k+ integers', () => {
    expect(formatStatCount(10000)).toBe('10k+');
    expect(formatStatCount(12500)).toBe('12k+');
    expect(formatStatCount(25000)).toBe('25k+');
  });
});

describe('AboutSection Component', () => {
  it('renders narrative and exact social channels', () => {
    render(<AboutSection overviewData={{ total_repos: 40, total_commits: 370, is_mock: false }} />);

    expect(screen.getByText('About')).toBeInTheDocument();
    expect(screen.getByText(/I am a full-stack engineer who turns messy business workflows/i)).toBeInTheDocument();

    expect(screen.getByText('github')).toHaveAttribute('href', 'https://github.com/myrson2');
    expect(screen.getByText('linkedin')).toHaveAttribute('href', 'https://linkedin.com');
    expect(screen.getByText('facebook')).toHaveAttribute('href', 'https://facebook.com');
    expect(screen.getByText('instagram')).toHaveAttribute('href', 'https://instagram.com');
  });

  it('renders exactly 2 panels in order: Repositories (left) then Commits (right)', () => {
    const { container } = render(
      <AboutSection overviewData={{ total_repos: 40, total_commits: 370, is_mock: false }} />
    );

    const statItems = container.querySelectorAll('.stat-item');
    expect(statItems).toHaveLength(2);

    expect(statItems[0].querySelector('.stat-counter')?.textContent).toBe('40');
    expect(statItems[0].querySelector('.stat-label')?.textContent).toBe('Repositories');

    expect(statItems[1].querySelector('.stat-counter')?.textContent).toBe('370');
    expect(statItems[1].querySelector('.stat-label')?.textContent).toBe('Commits');
  });

  it('ensures Tech Stacks and Hackathons are NOT in the document', () => {
    render(<AboutSection overviewData={{ total_repos: 40, total_commits: 370, is_mock: false }} />);

    expect(screen.queryByText('Tech Stacks')).not.toBeInTheDocument();
    expect(screen.queryByText('Hackathons')).not.toBeInTheDocument();
    expect(screen.queryByText('10')).not.toBeInTheDocument();
    expect(screen.queryByText('10x')).not.toBeInTheDocument();
  });

  it('renders em-dash placeholders when overviewData is null', () => {
    const { container } = render(<AboutSection overviewData={null} />);

    const statItems = container.querySelectorAll('.stat-item');
    expect(statItems).toHaveLength(2);

    expect(statItems[0].querySelector('.stat-counter')?.textContent).toBe('—');
    expect(statItems[0].querySelector('.stat-label')?.textContent).toBe('Repositories');

    expect(statItems[1].querySelector('.stat-counter')?.textContent).toBe('—');
    expect(statItems[1].querySelector('.stat-label')?.textContent).toBe('Commits');
  });

  it('renders exact counts with commas below 10,000 and k+ at or above 10,000', () => {
    const { rerender, container } = render(
      <AboutSection overviewData={{ total_repos: 40, total_commits: 1420, is_mock: false }} />
    );

    let statItems = container.querySelectorAll('.stat-item');
    expect(statItems[1].querySelector('.stat-counter')?.textContent).toBe('1,420');

    rerender(<AboutSection overviewData={{ total_repos: 40, total_commits: 12500, is_mock: false }} />);
    statItems = container.querySelectorAll('.stat-item');
    expect(statItems[1].querySelector('.stat-counter')?.textContent).toBe('12k+');
  });

  it('renders fallback notice when is_mock is true and hides it when is_mock is false', () => {
    const { rerender } = render(
      <AboutSection overviewData={{ total_repos: 40, total_commits: 370, is_mock: true }} />
    );
    expect(screen.getByText('* Displaying sample telemetry (fallback mode)')).toBeInTheDocument();

    rerender(<AboutSection overviewData={{ total_repos: 40, total_commits: 370, is_mock: false }} />);
    expect(screen.queryByText('* Displaying sample telemetry (fallback mode)')).not.toBeInTheDocument();
  });
});

describe('fetchGitHubOverview api service', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('caches live response (is_mock: false) in localStorage', async () => {
    const liveData = {
      username: 'myrson2',
      total_repos: 40,
      total_commits: 370,
      status: 'Online',
      is_mock: false,
      cached_at: '2026-11-25T15:00:00Z',
    };

    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      json: async () => liveData,
    });

    const result = await fetchGitHubOverview('myrson2');
    expect(result).toEqual(liveData);

    const stored = JSON.parse(localStorage.getItem('portfolio_overview_cache'));
    expect(stored.total_repos).toBe(40);
    expect(stored.total_commits).toBe(370);
  });

  it('serves cached overview with is_mock: true when upstream returns mock data', async () => {
    localStorage.setItem(
      'portfolio_overview_cache',
      JSON.stringify({
        username: 'myrson2',
        total_repos: 40,
        total_commits: 370,
        status: 'Online',
        is_mock: false,
      })
    );

    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        username: 'myrson2',
        total_repos: 40,
        total_commits: 370,
        status: 'Online',
        is_mock: true,
      }),
    });

    const result = await fetchGitHubOverview('myrson2');
    expect(result.is_mock).toBe(true);
    expect(result.total_repos).toBe(40);
    expect(result.total_commits).toBe(370);
  });

  it('serves cached overview with is_mock: true when fetch fails', async () => {
    localStorage.setItem(
      'portfolio_overview_cache',
      JSON.stringify({
        username: 'myrson2',
        total_repos: 40,
        total_commits: 370,
        status: 'Online',
        is_mock: false,
      })
    );

    global.fetch = vi.fn().mockRejectedValueOnce(new Error('Network error'));

    const result = await fetchGitHubOverview('myrson2');
    expect(result.is_mock).toBe(true);
    expect(result.total_repos).toBe(40);
    expect(result.total_commits).toBe(370);
  });

  it('falls back to static defaults (40 repos, 370 commits) when fetch fails and cache is empty', async () => {
    global.fetch = vi.fn().mockRejectedValueOnce(new Error('Network error'));

    const result = await fetchGitHubOverview('myrson2');
    expect(result.is_mock).toBe(true);
    expect(result.total_repos).toBe(40);
    expect(result.total_commits).toBe(370);
  });
});
