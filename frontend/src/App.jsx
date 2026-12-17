import { useEffect, useRef, useState } from 'react';
import { getCategories, getPlatforms, getVersions, getWeapons } from './api/catalogueClient.js';
import { useApiData } from './api/useApiData.js';
import WeaponBuilder from './features/builder/WeaponBuilder.jsx';
import BuildComparison from './features/builder/BuildComparison.jsx';
import CatalogueFilters from './features/catalogue/CatalogueFilters.jsx';
import WeaponDetail from './features/catalogue/WeaponDetail.jsx';
import WeaponResults from './features/catalogue/WeaponResults.jsx';

// How long to wait after the user stops typing before searching, so a
// request is not sent for every key press.
const SEARCH_DELAY_MILLISECONDS = 300;

function findLabel(options, selectedId, getLabel) {
  if (options.status !== 'success') {
    return null;
  }
  const match = options.data.find((option) => String(option.id) === selectedId);
  return match ? getLabel(match) : null;
}

export default function App() {
  // Filter values are kept as text, because that is what form fields use.
  // An empty string means "no filter".
  const [searchText, setSearchText] = useState('');
  const [search, setSearch] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [versionId, setVersionId] = useState('');
  const [platformId, setPlatformId] = useState('');
  const [selectedWeaponId, setSelectedWeaponId] = useState(null);
  // True while the selected weapon is open in the customisation builder.
  const [isCustomising, setIsCustomising] = useState(false);
  const [isComparing, setIsComparing] = useState(false);
  const main = useRef(null);

  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchText.trim()), SEARCH_DELAY_MILLISECONDS);
    return () => clearTimeout(timer);
  }, [searchText]);

  const versions = useApiData((signal) => getVersions(signal), []);
  const platforms = useApiData((signal) => getPlatforms(signal), []);
  const categories = useApiData(
    (signal) => getCategories({ versionId, platformId }, signal),
    [versionId, platformId],
  );
  const weapons = useApiData(
    (signal) => getWeapons({ search, categoryId, versionId, platformId }, signal),
    [search, categoryId, versionId, platformId],
  );

  const hasFilters = searchText !== '' || categoryId !== '' || versionId !== '' || platformId !== '';

  // Which categories are verified depends on the version and platform, so
  // the chosen category may not exist for the new choice. Clearing it avoids
  // asking the backend for a category it would reject.
  function changeVersion(newVersionId) {
    setVersionId(newVersionId);
    setCategoryId('');
  }

  function changePlatform(newPlatformId) {
    setPlatformId(newPlatformId);
    setCategoryId('');
  }

  function clearFilters() {
    setSearchText('');
    setSearch('');
    setCategoryId('');
    setVersionId('');
    setPlatformId('');
  }

  function retryEverything() {
    versions.retry();
    platforms.retry();
    categories.retry();
    weapons.retry();
  }

  function showWeapon(weaponId, customising = false) {
    setSelectedWeaponId(weaponId);
    setIsCustomising(customising);
    main.current.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }

  function navigate(comparing) {
    setIsComparing(comparing);
    setSelectedWeaponId(null);
    setIsCustomising(false);
    window.scrollTo(0, 0);
  }

  const versionLabel = findLabel(versions, versionId, (version) => version.label);
  const platformLabel = findLabel(platforms, platformId, (platform) => platform.name);
  const scopeDescription = `${versionLabel || 'any game version'} on ${platformLabel || 'any platform'}`;

  return (
    <div className="app">
      <header className="app-header">
        <div className="app-header__inner">
          <h1 className="app-title">
            GTA 6 <span className="app-title__accent">Weapon Builder</span>
          </h1>
          <nav className="app-nav" aria-label="Main navigation">
            <button type="button" className="app-nav__item" aria-current={!isComparing ? 'page' : undefined}
              onClick={() => navigate(false)}>
              Catalogue
            </button>
            <button type="button" className="app-nav__item" aria-current={isComparing ? 'page' : undefined}
              onClick={() => navigate(true)}>
              Compare builds
            </button>
          </nav>
        </div>
      </header>

      <main className="app-main" ref={main} tabIndex={-1}>
        {isComparing ? (
          <BuildComparison
            versionId={versionId}
            platformId={platformId}
            scopeDescription={scopeDescription}
          />
        ) : selectedWeaponId === null ? (
          <>
            <div className="page-intro">
              <h2>Weapon catalogue</h2>
              <p>
                Browse weapons and attachments. Each fact is labelled as verified in-game or community sourced from
                MetaForge. Community data has no known game version or platform, so it is hidden when you choose one.
              </p>
            </div>
            <CatalogueFilters
              searchText={searchText}
              onSearchTextChange={setSearchText}
              categoryId={categoryId}
              onCategoryChange={setCategoryId}
              versionId={versionId}
              onVersionChange={changeVersion}
              platformId={platformId}
              onPlatformChange={changePlatform}
              categories={categories}
              versions={versions}
              platforms={platforms}
              hasFilters={hasFilters}
              onClear={clearFilters}
            />
            <WeaponResults
              weapons={{ ...weapons, retry: retryEverything }}
              hasFilters={hasFilters}
              onClearFilters={clearFilters}
              onSelectWeapon={showWeapon}
            />
          </>
        ) : !isCustomising ? (
          <WeaponDetail
            weaponId={selectedWeaponId}
            versionId={versionId}
            platformId={platformId}
            scopeDescription={scopeDescription}
            onBack={() => showWeapon(null)}
            onCustomise={() => showWeapon(selectedWeaponId, true)}
          />
        ) : (
          <WeaponBuilder
            weaponId={selectedWeaponId}
            versionId={versionId}
            platformId={platformId}
            scopeDescription={scopeDescription}
            onBack={() => showWeapon(selectedWeaponId)}
          />
        )}
      </main>

      <footer className="app-footer">
        <p>Game data provided by <a href="https://metaforge.app">MetaForge</a></p>
        <p>A fan-made tool. Not affiliated with or endorsed by MetaForge or Rockstar Games.</p>
      </footer>
    </div>
  );
}
