"""What Windows can be asked to do, one module per part of it.

Plugins reach these through `ctx`, each behind the scope that grants it. Import
the modules directly: they pull in different Windows libraries, and a core that
only sets the volume has no reason to load the screenshot one.
"""
