# PyEuropePMC Scripts

This directory contains utility scripts for maintaining and working with PyEuropePMC.

## RDF Mapping Synchronization

### sync_rdf_mappings.py

**Purpose**: Automatically synchronize RML mappings from the YAML configuration file.

The YAML file (`src/pyeuropepmc/conf/rdf_map.yml`) is the **source of truth** for all RDF mappings. This script reads the YAML configuration and generates the corresponding RML Turtle file (`src/pyeuropepmc/conf/rml_mappings.ttl`).

**Usage**:

```bash
# Sync mappings (default paths)
python scripts/sync_rdf_mappings.py

# Specify custom paths
python examples/scripts/sync_rdf_mappings.py --yaml src/pyeuropepmc/conf/rdf_map.yml --rml src/pyeuropepmc/conf/rml_mappings.ttl

# Show help
python scripts/sync_rdf_mappings.py --help
```

**When to run**:
- After modifying `src/pyeuropepmc/conf/rdf_map.yml`
- After adding new entity types
- After changing field mappings or predicates

**What it does**:
1. Reads the YAML configuration (`src/pyeuropepmc/conf/rdf_map.yml`)
2. Extracts namespace prefixes
3. Generates RML mappings for each entity type
4. Writes the complete RML file (`src/pyeuropepmc/conf/rml_mappings.ttl`)

**Important notes**:
- The generated RML file includes a header indicating it's auto-generated
- Do not manually edit `src/pyeuropepmc/conf/rml_mappings.ttl` - changes will be overwritten
- Always edit `src/pyeuropepmc/conf/rdf_map.yml` instead
- Run this script after making changes to keep files in sync

**Example workflow**:

```bash
# 1. Edit the YAML configuration
vim src/pyeuropepmc/conf/rdf_map.yml

# 2. Sync the RML mappings
python scripts/sync_rdf_mappings.py

# 3. Verify changes
git diff src/pyeuropepmc/conf/rml_mappings.ttl

# 4. Test the mappings
python -m pytest tests/mappers/
```

## Other Scripts

### xml_to_rdf.py
Converts XML documents to RDF using the YAML-based RDFMapper.

### xml_to_rdf_rml.py
Converts XML documents to RDF using the RML-based RMLRDFizer.

### enhanced_rdf_example.py
Converts two sample search results to RDF with `convert_search_to_rdf` and writes
`enhanced_rdf_output.ttl`. Runs offline.

---

For more information, see the main [PyEuropePMC documentation](../README.md).
