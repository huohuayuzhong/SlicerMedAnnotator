"""3D Slicer scripted module entry point."""
from slicer.ScriptedLoadableModule import (ScriptedLoadableModule, ScriptedLoadableModuleWidget,
                                         ScriptedLoadableModuleLogic, ScriptedLoadableModuleTest)


class MedAnnotator(ScriptedLoadableModule):
    def __init__(self, parent):
        super().__init__(parent)
        from MedAnnotatorLib import EMAIL
        from MedAnnotatorLib.i18n import configure, tr
        import qt
        configure(qt.QSettings().value("MedAnnotator/Language", ""), qt.QLocale.system().name())
        parent.title = "MedAnnotator"
        parent.categories = ["Segmentation", "Informatics"]
        parent.dependencies = ["Markups", "Segmentations", "SegmentEditor", "Volumes"]
        parent.contributors = []
        parent.helpText = (tr("Annotate grayscale images locally with image labels, instance boxes and masks, landmarks and skeletons. Use Practice for sample tasks and Help for guides and file formats. Save a bundle before leaving.")) + "\n" + EMAIL
        parent.acknowledgementText = tr("Built with 3D Slicer Markups and Segment Editor.")


class MedAnnotatorWidget(ScriptedLoadableModuleWidget):
    def setup(self):
        super().setup()
        from MedAnnotatorLib.workbench import Workbench
        self.workbench = Workbench(self.layout)

    def enter(self):
        self.workbench.enter()

    def exit(self):
        if hasattr(self, "workbench"):
            self.workbench.exit()

    def cleanup(self):
        if hasattr(self, "workbench"):
            self.workbench.cleanup()


class MedAnnotatorLogic(ScriptedLoadableModuleLogic):
    def create(self, volume, template):
        from MedAnnotatorLib.scene import Session
        return Session(volume, template)

    def load(self, volume, path):
        from MedAnnotatorLib.scene import Session
        return Session.load(volume, path)


class MedAnnotatorTest(ScriptedLoadableModuleTest):
    def runTest(self):
        from pathlib import Path
        import slicer
        import numpy as np
        from MedAnnotatorLib import model
        from MedAnnotatorLib.scene import Session
        volume = slicer.util.addVolumeFromArray(np.zeros((4, 12, 12), np.int16), name="MedAnnotator self-test")
        session = None
        try:
            template = model.read_template(Path(__file__).parent / "Resources" / "Templates" / "01_general.json")
            session = Session(volume, template)
            session.set_value(None, "finding", "positive")
            session.add_instance("lesion", session.geometry.box_from_drag([1, 1, 2], [4, 4, 2], 2))
            self.assertFalse(session.issues())
        finally:
            if session:
                session.dispose()
            slicer.mrmlScene.RemoveNode(volume)
