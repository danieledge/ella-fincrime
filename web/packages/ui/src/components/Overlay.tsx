import type { ReactNode } from 'react';
import { Dialog, Heading, Modal, ModalOverlay } from 'react-aria-components';

export interface OverlayProps {
  title: string;
  isOpen: boolean;
  onClose: () => void;
  side?: 'center' | 'right';
  children: ReactNode;
}

/** Modal dialog or right-hand drawer. Focus is trapped, Escape closes, focus returns to the trigger. */
export function Overlay({ title, isOpen, onClose, side = 'center', children }: OverlayProps) {
  return (
    <ModalOverlay
      isOpen={isOpen}
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      isDismissable
      className="overlay"
      data-side={side}
    >
      <Modal className={`float ${side === 'right' ? 'drawer' : 'modal'}`}>
        <Dialog aria-label={title} style={{ outline: 'none' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 10 }}>
            <Heading slot="title" level={2}>
              {title}
            </Heading>
            <button type="button" className="btn" onClick={onClose}>
              Close
            </button>
          </div>
          {children}
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}
