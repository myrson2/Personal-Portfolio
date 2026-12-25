import React from 'react';

export function formatStatCount(value) {
  if (value == null || Number.isNaN(Number(value))) return '—';
  const num = Number(value);
  if (num >= 10000) {
    return `${Math.floor(num / 1000)}k+`;
  }
  return num.toLocaleString('en-US');
}

export default function AboutSection({ overviewData }) {
  return (
    <section className="editorial-section" id="about">
      <div className="editorial-label">About</div>
      <div className="editorial-content">
        <p className="about-narrative">
          I am a full-stack engineer who turns messy business workflows into clean, scalable software.
          I design systems with a focus on efficiency, reliability, and maintainability while leveraging AI tools.
        </p>
        <p className="about-narrative">
          Beyond professional work, I build side projects for the joy of learning and exploring new technologies.
          Driven purely by curiosity and a love for the craft.
        </p>

        {/* Inline Socials */}
        <div className="about-socials">
          <a href="https://github.com/myrson2" target="_blank" rel="noopener noreferrer">github</a>
          <span>/</span>
          <a href="https://linkedin.com" target="_blank" rel="noopener noreferrer">linkedin</a>
          <span>/</span>
          <a href="https://facebook.com" target="_blank" rel="noopener noreferrer">facebook</a>
          <span>/</span>
          <a href="https://instagram.com" target="_blank" rel="noopener noreferrer">instagram</a>
        </div>

        {/* 2-Panel Proof of Work Stat Bar */}
        <div className="stat-bar border-top pt-3 mt-1">
          <div className="stat-item">
            <div className="stat-counter">{formatStatCount(overviewData?.total_repos)}</div>
            <div className="stat-label">Repositories</div>
          </div>
          <div className="stat-item">
            <div className="stat-counter">{formatStatCount(overviewData?.total_commits)}</div>
            <div className="stat-label">Commits</div>
          </div>
        </div>

        {overviewData?.is_mock && (
          <div className="small text-muted font-monospace mt-1">
            * Displaying sample telemetry (fallback mode)
          </div>
        )}
      </div>
    </section>
  );
}
