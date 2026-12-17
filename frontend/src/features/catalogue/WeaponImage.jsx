import { useState } from 'react';
import { isWebAddress } from './webAddress.js';

// asset_ref is either a web address or a path to a file in frontend/public,
// such as "images/example.png". Anything else is not used.
function findImageSource(assetRef) {
  if (isWebAddress(assetRef)) {
    return assetRef;
  }
  if (assetRef.includes(':')) {
    return null;
  }
  return '/' + assetRef.replace(/^\/+/, '');
}

// The elements are spans rather than divs so an image can sit inside a
// button, such as a clickable weapon card. CSS displays them as blocks.
function ImagePlaceholder({ message }) {
  return (
    <span className="weapon-image weapon-image--placeholder">
      <span className="weapon-image__placeholder-icon" aria-hidden="true" />
      <span className="weapon-image__placeholder-text">{message}</span>
    </span>
  );
}

// Shows one image the API has cleared for display, or a neutral placeholder.
// image is null when no image can be displayed; unavailableReason says why.
export default function WeaponImage({ image, unavailableReason, altText }) {
  if (!image) {
    return <ImagePlaceholder message={unavailableReason || 'No image available'} />;
  }

  const source = findImageSource(image.asset_ref);
  if (!source) {
    return <ImagePlaceholder message="Image reference cannot be used" />;
  }
  return <HostedOrLocalImage key={source} source={source} altText={altText} />;
}

function HostedOrLocalImage({ source, altText }) {
  const [failedToLoad, setFailedToLoad] = useState(false);
  if (failedToLoad) {
    return <ImagePlaceholder message="Image file could not be loaded" />;
  }

  return (
    <span className="weapon-image">
      <img src={source} alt={altText} loading="lazy" decoding="async" onError={() => setFailedToLoad(true)} />
    </span>
  );
}

export function ImageCredit({ image }) {
  if (!image.attribution) {
    return null;
  }
  return (
    <figcaption className="image-credit">
      Credit: {image.attribution}
      {!image.attribution_verified && <span className="tag tag--warning">Credit not verified</span>}
    </figcaption>
  );
}
