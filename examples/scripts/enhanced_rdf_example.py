#!/usr/bin/env python3
"""
Search results to RDF

Converts two sample Europe PMC search results to RDF with
``convert_search_to_rdf`` and writes them as Turtle to
``enhanced_rdf_output.ttl`` in the current directory.

Usage:
    python enhanced_rdf_example.py
"""

from pyeuropepmc.mappers.converters import convert_search_to_rdf


def main():
    """Convert sample search results to RDF and save them as Turtle."""
    # Sample data - in real usage, this would come from Europe PMC API
    sample_search_results = {
        "resultList": {
            "result": [
                {
                    "doi": "10.1038/nature12345",
                    "title": "Advances in Cancer Immunotherapy",
                    "pmcid": "PMC123456",
                    "pmid": "12345678",
                    "authorString": "Smith J, Johnson A, Brown R",
                    "journalTitle": "Nature",
                    "pubYear": "2023",
                    "citedByCount": 25,
                },
                {
                    "doi": "10.1038/nature12346",
                    "title": "Novel Therapeutic Approaches",
                    "pmcid": "PMC123457",
                    "pmid": "12345679",
                    "authorString": "Johnson A, Davis M, Wilson K",
                    "journalTitle": "Nature Medicine",
                    "pubYear": "2023",
                    "citedByCount": 15,
                },
            ]
        }
    }

    dataset = convert_search_to_rdf(sample_search_results["resultList"]["result"])

    output_file = "enhanced_rdf_output.ttl"
    dataset.serialize(destination=output_file, format="turtle")
    print(f"Wrote {len(dataset)} triples to {output_file}")


if __name__ == "__main__":
    main()
