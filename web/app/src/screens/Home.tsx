import { useState } from 'react';
import { Overlay } from '@ella/ui';
import { Chat } from '../components/Chat';
import { HowAnswered } from '../components/HowAnswered';
import { Rail } from '../components/Rail';
import { Stage } from '../components/Stage';
import { useAsk } from '../state/ask';

export function Home() {
  const { turns, selected, stage, setStage } = useAsk();
  const [how, setHow] = useState(false);
  const turn = turns.find((t) => t.id === selected) ?? turns[turns.length - 1];
  return (
    <div className="home" data-stage={stage}>
      <Rail />
      <div className="home-center">
        <div className="home-bar">
          <h1>Ask and explore</h1>
          <div style={{ display: 'flex', gap: 6 }}>
            {stage ? (
              <button type="button" className="btn" onClick={() => setHow(true)}>
                How this was answered
              </button>
            ) : null}
            <button type="button" className="btn" aria-pressed={stage} onClick={() => setStage(!stage)}>
              Adaptive stage: {stage ? 'on' : 'off'}
            </button>
          </div>
        </div>
        <Chat inline={!stage} />
      </div>
      {stage ? (
        <div className="home-side">
          <Stage />
        </div>
      ) : (
        <div className="home-side">
          <HowAnswered turn={turn} />
        </div>
      )}
      <Overlay title="How this was answered" isOpen={how} onClose={() => setHow(false)} side="right">
        <HowAnswered turn={turn} />
      </Overlay>
    </div>
  );
}
