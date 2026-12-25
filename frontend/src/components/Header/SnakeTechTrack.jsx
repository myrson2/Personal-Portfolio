import React, { useState, useEffect, useRef } from 'react';
import { TECH_STACK } from '../Icons/TechIcons';

export default function SnakeTechTrack() {
  const trackRef = useRef(null);
  const headRef = useRef(null);
  const segmentRefs = useRef([]);

  const [reducedMotion, setReducedMotion] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });

  const [trackWidth, setTrackWidth] = useState(600);

  const isHoveredRef = useRef(false);
  const headXRef = useRef(180);
  const trackWidthRef = useRef(600);
  const requestRef = useRef(null);
  const lastTimeRef = useRef(null);

  // Responsive dimensions
  const isMobile = typeof window !== 'undefined' && window.innerWidth <= 768;
  const badgeSize = isMobile ? 34 : 38;
  const gap = isMobile ? 6 : 8;
  const pitch = badgeSize + gap;
  const totalSegments = 12; // 1 head + 11 icons
  const snakeLength = (totalSegments - 1) * pitch + badgeSize;
  const loopLength = Math.max(trackWidth, snakeLength + 100);

  // Compute segment X position with seamless wrap-around: range [-badgeSize, loopLength - badgeSize)
  const getSegmentX = (headPos, index, lLength, p, bSize) => {
    const raw = headPos - index * p;
    return (((raw + bSize) % lLength + lLength) % lLength) - bSize;
  };

  // Detect prefers-reduced-motion preference changes
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mql = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (e) => setReducedMotion(e.matches);
    if (mql.addEventListener) {
      mql.addEventListener('change', onChange);
      return () => mql.removeEventListener('change', onChange);
    } else if (mql.addListener) {
      mql.addListener(onChange);
      return () => mql.removeListener(onChange);
    }
  }, []);

  // Track size observer on mount / window resize
  useEffect(() => {
    const updateSize = () => {
      if (trackRef.current) {
        const w = trackRef.current.clientWidth;
        if (w > 0) {
          setTrackWidth(w);
          trackWidthRef.current = w;
        }
      }
    };
    updateSize();
    window.addEventListener('resize', updateSize);
    return () => window.removeEventListener('resize', updateSize);
  }, []);

  // Main 60fps animation loop
  useEffect(() => {
    if (reducedMotion) return;

    const speed = 44; // Continuous subtle crawl: ~44 pixels/sec
    lastTimeRef.current = performance.now();

    const tick = (now) => {
      const delta = (now - lastTimeRef.current) / 1000;
      lastTimeRef.current = now;

      if (!isHoveredRef.current && delta < 0.25) {
        headXRef.current += speed * delta;
        const currentL = Math.max(trackWidthRef.current, snakeLength + 100);
        if (headXRef.current >= currentL) {
          headXRef.current = headXRef.current % currentL;
        }

        const currentHeadX = headXRef.current;

        // Apply direct transforms for 60fps performance without React re-renders
        if (headRef.current) {
          const hX = getSegmentX(currentHeadX, 0, currentL, pitch, badgeSize);
          headRef.current.style.transform = `translate3d(${hX}px, 0, 0)`;
        }

        segmentRefs.current.forEach((el, idx) => {
          if (el) {
            const segX = getSegmentX(currentHeadX, idx + 1, currentL, pitch, badgeSize);
            el.style.transform = `translate3d(${segX}px, 0, 0)`;
          }
        });
      }

      requestRef.current = requestAnimationFrame(tick);
    };

    requestRef.current = requestAnimationFrame(tick);
    return () => {
      if (requestRef.current) cancelAnimationFrame(requestRef.current);
    };
  }, [reducedMotion, trackWidth, badgeSize, pitch, snakeLength]);

  const handleMouseEnter = () => {
    isHoveredRef.current = true;
  };

  const handleMouseLeave = () => {
    isHoveredRef.current = false;
    lastTimeRef.current = performance.now();
  };

  // Initial coordinates for first render / testing assertions
  const initialHeadX = headXRef.current;

  return (
    <div
      ref={trackRef}
      className={`snake-tech-track ${reducedMotion ? 'reduced-motion' : ''}`}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
    >
      {/* Background retro dashed runway lane */}
      <div className="snake-track-lane" aria-hidden="true" />

      {/* Segment 0: Black square snake head with pixel eyes */}
      <div
        ref={headRef}
        className="hero-tech-badge snake-head"
        aria-label="Snake Head"
        title="Snake Head"
        style={
          reducedMotion
            ? {}
            : {
                transform: `translate3d(${getSegmentX(
                  initialHeadX,
                  0,
                  loopLength,
                  pitch,
                  badgeSize
                )}px, 0, 0)`
              }
        }
      >
        <div className="snake-head-inner">
          <div className="snake-head-face">
            <div className="snake-eye">
              <div className="snake-pupil" />
            </div>
            <div className="snake-eye">
              <div className="snake-pupil" />
            </div>
          </div>
        </div>
      </div>

      {/* Segments 1..11: Tech Stack Badges in exact order */}
      {TECH_STACK.map((tech, idx) => {
        const segX = getSegmentX(initialHeadX, idx + 1, loopLength, pitch, badgeSize);
        return (
          <div
            key={tech.name}
            ref={(el) => (segmentRefs.current[idx] = el)}
            className="hero-tech-badge snake-segment"
            title={tech.name}
            aria-label={tech.name}
            style={reducedMotion ? {} : { transform: `translate3d(${segX}px, 0, 0)` }}
          >
            <span className="hero-tech-icon" style={{ color: tech.color }}>
              {tech.render(isMobile ? 18 : 21)}
            </span>
          </div>
        );
      })}
    </div>
  );
}
