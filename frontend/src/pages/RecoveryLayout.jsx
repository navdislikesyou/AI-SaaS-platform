import React from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';

/** Frame password recovery in the same editorial AXON language as sign-in. */
export default function RecoveryLayout({ eyebrow, title, description, children }) {
  return (
    <main className="auth-page recovery-page">
      <section className="recovery-story" aria-label="AXON account recovery">
        <Link className="recovery-brand" to="/">AXON<span>.</span></Link>
        <div className="recovery-story-content">
          <p className="recovery-kicker">AI OPERATING WORKSPACE / ACCOUNT SECURITY</p>
          <h1>YOUR WORKSPACE<br /><em>AWAITS.</em></h1>
          <p>One secure step back to the intelligence behind your work.</p>
          <div className="recovery-orbit" aria-hidden="true">
            <span className="recovery-orbit-core" />
            <span className="recovery-orbit-node recovery-orbit-node-one" />
            <span className="recovery-orbit-node recovery-orbit-node-two" />
            <span className="recovery-orbit-node recovery-orbit-node-three" />
          </div>
        </div>
        <p className="recovery-story-footer">PRIVATE BY DESIGN <span>/</span> BUILT FOR YOUR TEAM</p>
      </section>
      <section className="auth-right recovery-form-side">
        <motion.div
          className="auth-panel recovery-panel"
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.65 }}
        >
          <div className="recovery-step">{eyebrow}</div>
          <div className="auth-panel-header">
            <h2 className="auth-panel-title">{title}</h2>
            <p className="auth-panel-subtitle">{description}</p>
          </div>
          {children}
          <Link className="recovery-back" to="/login">Back to sign in</Link>
        </motion.div>
      </section>
    </main>
  );
}
