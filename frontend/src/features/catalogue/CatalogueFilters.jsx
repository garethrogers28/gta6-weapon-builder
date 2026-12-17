// The search box and the category, version and platform filters. The options
// come from the API: verified versions and platforms, and categories that are
// verified or community sourced.

function FilterSelect({ id, label, anyLabel, value, onChange, options, getOptionLabel, hideWhenEmpty }) {
  let note = null;
  if (options.status === 'loading') {
    note = 'Loading…';
  } else if (options.status === 'error') {
    note = 'Could not be loaded';
  } else if (hideWhenEmpty && options.data.length === 0) {
    return null;
  }
  const items = options.status === 'success' ? options.data : [];

  return (
    <div className="filters__field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value)} disabled={items.length === 0}>
        <option value="">{anyLabel}</option>
        {items.map((item) => (
          <option key={item.id} value={String(item.id)}>
            {getOptionLabel(item)}
          </option>
        ))}
      </select>
      {note && <span className="filters__note">{note}</span>}
    </div>
  );
}

export function CategoryFilter({ id, value, onChange, categories }) {
  return (
    <FilterSelect
      id={id}
      label="Category"
      anyLabel="All categories"
      value={value}
      onChange={onChange}
      options={categories}
      getOptionLabel={(category) => category.name}
    />
  );
}

export default function CatalogueFilters({
  searchText,
  onSearchTextChange,
  categoryId,
  onCategoryChange,
  versionId,
  onVersionChange,
  platformId,
  onPlatformChange,
  categories,
  versions,
  platforms,
  hasFilters,
  onClear,
}) {
  return (
    <form className="filters" role="search" onSubmit={(event) => event.preventDefault()}>
      <div className="filters__field filters__field--search">
        <label htmlFor="weapon-search">Search weapons</label>
        <input
          id="weapon-search"
          type="search"
          placeholder="Weapon name"
          // The API accepts searches of up to 100 characters.
          maxLength={100}
          value={searchText}
          onChange={(event) => onSearchTextChange(event.target.value)}
        />
      </div>
      <CategoryFilter
        id="category-filter"
        value={categoryId}
        onChange={onCategoryChange}
        categories={categories}
      />
      <FilterSelect
        id="version-filter"
        hideWhenEmpty
        label="Game version"
        anyLabel="Any version"
        value={versionId}
        onChange={onVersionChange}
        options={versions}
        getOptionLabel={(version) => version.label}
      />
      <FilterSelect
        id="platform-filter"
        hideWhenEmpty
        label="Platform"
        anyLabel="Any platform"
        value={platformId}
        onChange={onPlatformChange}
        options={platforms}
        getOptionLabel={(platform) => platform.name}
      />
      <button type="button" className="button button--ghost filters__clear" onClick={onClear} disabled={!hasFilters}>
        Clear filters
      </button>
    </form>
  );
}
