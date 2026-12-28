"""File operations and schema validation for ct600 module."""

import xml.etree.ElementTree as ET
import yaml
import json
from datetime import date
from pathlib import Path
from time import strptime
from typing import Dict, Set, Any, Optional

from .constants import (
    XBRL_LINKBASE_NS, XLINK_NS, INLINE_XBRL_NS,
    FRC_SCHEMA_PATTERN, DPL_SCHEMA_PATTERN, CT_SCHEMA_PATTERN,
    YAML_EXTENSIONS, JSON_EXTENSIONS
)
from .exceptions import (
    BundleCreationError, FileOperationError, SchemaValidationError
)


def load_file_bytes(filepath: str) -> bytes:
    """Load a file and return its contents as bytes.
    
    Args:
        filepath: Path to the file to load
        
    Returns:
        File contents as bytes
        
    Raises:
        FileOperationError: If file cannot be read
    """
    try:
        with open(filepath, "rb") as f:
            return f.read()
    except Exception as e:
        raise FileOperationError(
            f"Could not read file: {str(e)}", 
            filename=filepath, 
            original_error=e
        )


def load_computations_file(filepath: str) -> bytes:
    """Load a computations file.
    
    Args:
        filepath: Path to the computations file
        
    Returns:
        File contents as bytes
        
    Raises:
        FileOperationError: If file cannot be read
    """
    try:
        return load_file_bytes(filepath)
    except FileOperationError as e:
        raise FileOperationError(
            f"Could not read computations file: {str(e)}", 
            filename=filepath, 
            original_error=e.original_error
        )


def load_accounts_file(filepath: str) -> bytes:
    """Load an accounts file.
    
    Args:
        filepath: Path to the accounts file
        
    Returns:
        File contents as bytes
        
    Raises:
        FileOperationError: If file cannot be read
    """
    try:
        return load_file_bytes(filepath)
    except FileOperationError as e:
        raise FileOperationError(
            f"Could not read accounts file: {str(e)}", 
            filename=filepath, 
            original_error=e.original_error
        )


def form_date(value, box):
    """Read a YAML date or a JSON ISO date, without accepting partial dates."""
    if type(value) is date:
        return value
    try:
        parsed = date(*strptime(str(value), '%Y-%m-%d')[:3])
    except ValueError:
        raise BundleCreationError(f'{box}: expected a date (YYYY-MM-DD)') from None
    if parsed.isoformat() != value:
        raise BundleCreationError(f'{box}: expected a date (YYYY-MM-DD)')
    return parsed


def _decimal_key(key):
    return isinstance(key, str) and (key[1:] if key.startswith('+') else key).isdecimal()


def _form_mapping(pairs, *, numbered=False):
    """Canonicalise keys before inserting them, while duplicates are still visible."""
    result = {}
    for key, value in pairs:
        if _decimal_key(key):
            key = int(key)
        if numbered and (type(key) is not int or key <= 0):
            raise BundleCreationError(f"Invalid form box number {key!r}")
        if key in result:
            raise BundleCreationError(f"Duplicate form key {key!r}")
        result[key] = value
    return result


class _FormLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        # Interpret leading zeros as decimal, but preserve other YAML integer
        # spellings (e.g. 0x203) through SafeLoader rather than losing a box.
        def box_key(key):
            if _decimal_key(key.value):
                return key.value
            return self.construct_object(key, deep=deep)

        return _form_mapping(
            (box_key(key), self.construct_object(value, deep=deep))
            for key, value in node.value
        )


def normalize_form_values(values):
    """Apply the same numeric key rules to mappings supplied directly by callers."""
    result = values
    for section in ("ct600", "ct600a"):
        boxes = values.get(section)
        if isinstance(boxes, dict) and any(type(key) is not int or key <= 0 for key in boxes):
            if result is values:
                result = values.copy()
            result[section] = _form_mapping(boxes.items(), numbered=True)
    return result


def load_form_values(filepath: str) -> Dict[str, Any]:
    """Load form values from YAML or JSON file.
    
    Args:
        filepath: Path to the form values file
        
    Returns:
        Parsed form values as dictionary
        
    Raises:
        FileOperationError: If file cannot be read or parsed
    """
    path = Path(filepath)
    
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
            
        suffix = path.suffix.lower()
        if suffix in JSON_EXTENSIONS:
            return json.loads(content, object_pairs_hook=_form_mapping)
        try:
            return yaml.load(content, Loader=_FormLoader)
        except yaml.YAMLError:
            if suffix in YAML_EXTENSIONS:
                raise
            return json.loads(content, object_pairs_hook=_form_mapping)
                
    except Exception as e:
        raise FileOperationError(
            f"Could not read form values file: {str(e)}", 
            filename=filepath, 
            original_error=e
        )


def load_config_file(filepath: str) -> Dict[str, Any]:
    """Load configuration from JSON file.
    
    Args:
        filepath: Path to the configuration file
        
    Returns:
        Parsed configuration as dictionary
        
    Raises:
        FileOperationError: If file cannot be read or parsed
    """
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        raise FileOperationError(
            f"Could not read config file: {str(e)}", 
            filename=filepath, 
            original_error=e
        )


def load_attachments(filepaths: list[str]) -> Dict[str, bytes]:
    """Load attachment files.
    
    Args:
        filepaths: List of paths to attachment files
        
    Returns:
        Dictionary mapping filename to file contents
        
    Raises:
        FileOperationError: If any file cannot be read
    """
    attachments = {}
    
    for filepath in filepaths:
        filename = Path(filepath).name
        try:
            attachments[filename] = load_file_bytes(filepath)
        except FileOperationError as e:
            raise FileOperationError(
                f"Could not read attachment: {str(e)}", 
                filename=filepath, 
                original_error=e.original_error
            )
    
    return attachments


def get_schema_refs(filepath: str) -> Set[str]:
    """Extract schema references from an XBRL file.
    
    Args:
        filepath: Path to the XBRL file
        
    Returns:
        Set of schema reference URLs
        
    Raises:
        FileOperationError: If file cannot be parsed
    """
    try:
        doc = ET.parse(filepath)
        
        schema_refs = set()
        for elt in doc.findall(".//ix:references/link:schemaRef", {
            "link": XBRL_LINKBASE_NS,
            "xlink": XLINK_NS,
            "ix": INLINE_XBRL_NS
        }):
            href = elt.get(f"{{{XLINK_NS}}}href")
            if href:
                schema_refs.add(href)
        
        return schema_refs
        
    except Exception as e:
        raise FileOperationError(
            f"Could not parse schema references: {str(e)}", 
            filename=filepath, 
            original_error=e
        )


def validate_schemas(accounts_file: str, computations_file: str) -> None:
    """Validate that required schemas are present in the files.
    
    Args:
        accounts_file: Path to the accounts file
        computations_file: Path to the computations file
        
    Raises:
        SchemaValidationError: If required schemas are missing
    """
    # Check accounts file schemas
    accounts_schemas = get_schema_refs(accounts_file)
    
    found_frc = any(s.startswith(FRC_SCHEMA_PATTERN) for s in accounts_schemas)
    found_dpl_in_accounts = any(s.startswith(DPL_SCHEMA_PATTERN) for s in accounts_schemas)
    
    # Check computations file schemas
    comps_schemas = get_schema_refs(computations_file)
    
    found_ct = any(s.startswith(CT_SCHEMA_PATTERN) for s in comps_schemas)
    found_dpl_in_comps = any(s.startswith(DPL_SCHEMA_PATTERN) for s in comps_schemas)
    
    # Collect missing schemas
    missing_schemas = []
    
    if not (found_dpl_in_accounts or found_dpl_in_comps):
        missing_schemas.append("DPL schema (not present in either file)")
    
    if not found_frc:
        missing_schemas.append("FRS schema (should be in company accounts)")
    
    if not found_ct:
        missing_schemas.append("CT schema (should be in computations file)")
    
    if missing_schemas:
        error_msg = "Schema validation failed:\n" + "\n".join(f"- {schema}" for schema in missing_schemas)
        raise SchemaValidationError(error_msg, missing_schemas=missing_schemas)


def validate_file_exists(filepath: Optional[str], file_type: str) -> str:
    """Validate that a file exists and return its path.
    
    Args:
        filepath: Path to check (can be None)
        file_type: Description of file type for error messages
        
    Returns:
        The validated filepath
        
    Raises:
        FileOperationError: If file is None or doesn't exist
    """
    if filepath is None:
        raise FileOperationError(f"Must specify a {file_type} file")
    
    if not Path(filepath).exists():
        raise FileOperationError(f"{file_type.title()} file not found", filename=filepath)
    
    return filepath