# -*- coding: utf-8 -*-
# Point Generalization Python Toolbox
# Compatible with ArcGIS Desktop / ArcMap 10.8 (Python 2.7)

import arcpy
import os
import math

class Toolbox(object):
    def __init__(self):
        self.label = "Point Generalization"
        self.alias = "pointgeneralization"
        self.description = "Groups nearby points and creates one representative point for each group."
        self.tools = [PointGeneralization]


class PointGeneralization(object):
    def __init__(self):
        self.label = "Point Generalization - Nearby Points"
        self.description = (
            "Groups points within the specified distance and creates one "
            "average/center point for each group."
        )
        self.canRunInBackground = False

    def getParameterInfo(self):
        # Input point layer
        p0 = arcpy.Parameter(
            displayName="Input Point Layer",
            name="input_points",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input")
        p0.filter.list = ["Point"]

        # Output point feature class
        p1 = arcpy.Parameter(
            displayName="Output Generalized Points",
            name="output_points",
            datatype="DEFeatureClass",
            parameterType="Required",
            direction="Output")
        p1.schema.geometryType = "Point"
        p1.schema.featureType = "Simple"
        p1.schema.clone = True

        # Grouping distance
        p2 = arcpy.Parameter(
            displayName="Grouping Distance",
            name="grouping_distance",
            datatype="GPDouble",
            parameterType="Required",
            direction="Input")
        p2.value = 300.0

        # Distance unit
        p3 = arcpy.Parameter(
            displayName="Distance Unit",
            name="distance_unit",
            datatype="GPString",
            parameterType="Required",
            direction="Input")
        p3.filter.type = "ValueList"
        p3.filter.list = ["Meters", "Kilometers", "Feet", "Miles"]
        p3.value = "Meters"

        return [p0, p1, p2, p3]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        # Warn if the input coordinate system is geographic.
        if parameters[0].value:
            try:
                desc = arcpy.Describe(parameters[0].value)
                sr = desc.spatialReference
                if sr and sr.type == "Geographic":
                    parameters[0].setWarningMessage(
                        "Input is in a Geographic Coordinate System (degrees). "
                        "For accurate distance grouping, project the data to a "
                        "coordinate system whose units match the selected distance."
                    )
            except:
                pass

        if parameters[2].value is not None:
            try:
                if float(parameters[2].value) <= 0:
                    parameters[2].setErrorMessage(
                        "Grouping distance must be greater than 0.")
            except:
                pass
        return

    def execute(self, parameters, messages):
        input_points = parameters[0].valueAsText
        output_points = parameters[1].valueAsText
        distance = float(parameters[2].valueAsText)
        unit = parameters[3].valueAsText

        arcpy.env.overwriteOutput = True

        # Convert requested distance to the input coordinate-system unit.
        desc = arcpy.Describe(input_points)
        sr = desc.spatialReference

        if sr.type == "Geographic":
            raise arcpy.ExecuteError(
                "Input layer uses latitude/longitude. "
                "Project the points to a projected coordinate system "
                "with linear units (preferably meters) before running this tool."
            )

        meters_per_unit = {
            "Meters": 1.0,
            "Kilometers": 1000.0,
            "Feet": 0.3048,
            "Miles": 1609.344
        }

        requested_meters = distance * meters_per_unit[unit]

        # ArcGIS spatial reference linear units conversion.
        if sr.linearUnitName == "Meter":
            map_distance = requested_meters
        elif sr.linearUnitName == "Kilometer":
            map_distance = requested_meters / 1000.0
        elif sr.linearUnitName == "Foot":
            map_distance = requested_meters / 0.3048
        elif sr.linearUnitName == "Mile":
            map_distance = requested_meters / 1609.344
        else:
            # Fallback for uncommon linear units.
            try:
                map_distance = sr.metersPerUnit and requested_meters / sr.metersPerUnit
            except:
                raise arcpy.ExecuteError(
                    "Unsupported coordinate-system linear unit: {0}".format(
                        sr.linearUnitName))

        messages.addMessage(
            "Grouping distance: {0} {1} ({2} map units).".format(
                distance, unit, map_distance))

        points = []

        with arcpy.da.SearchCursor(input_points, ["OID@", "SHAPE@XY"]) as cursor:
            for row in cursor:
                points.append((row[0], row[1][0], row[1][1]))

        if not points:
            raise arcpy.ExecuteError("Input layer contains no points.")

        messages.addMessage("Input points: {0}".format(len(points)))

        # Connected-component grouping:
        # if A is within the distance of B, they belong to the same group;
        # the relationship can continue through other nearby points.
        unassigned = set(range(len(points)))
        groups = []

        while unassigned:
            seed = unassigned.pop()
            group = [seed]
            queue = [seed]

            while queue:
                current = queue.pop()

                cx = points[current][1]
                cy = points[current][2]

                for idx in list(unassigned):
                    x = points[idx][1]
                    y = points[idx][2]

                    dx = x - cx
                    dy = y - cy

                    if math.sqrt(dx * dx + dy * dy) <= map_distance:
                        unassigned.remove(idx)
                        group.append(idx)
                        queue.append(idx)

            groups.append(group)

        messages.addMessage("Groups created: {0}".format(len(groups)))

        out_folder = os.path.dirname(output_points)
        out_name = os.path.basename(output_points)

        if arcpy.Exists(output_points):
            arcpy.Delete_management(output_points)

        arcpy.CreateFeatureclass_management(
            out_folder,
            out_name,
            "POINT",
            spatial_reference=sr)

        arcpy.AddField_management(output_points, "GROUP_ID", "LONG")
        arcpy.AddField_management(output_points, "POINT_COUNT", "LONG")

        with arcpy.da.InsertCursor(
                output_points,
                ["SHAPE@XY", "GROUP_ID", "POINT_COUNT"]) as icur:

            group_id = 1

            for group in groups:
                sum_x = 0.0
                sum_y = 0.0

                for idx in group:
                    sum_x += points[idx][1]
                    sum_y += points[idx][2]

                center_x = sum_x / float(len(group))
                center_y = sum_y / float(len(group))

                icur.insertRow([
                    (center_x, center_y),
                    group_id,
                    len(group)
                ])

                group_id += 1

        messages.addMessage(
            "Completed successfully. Output points: {0}".format(len(groups)))
        messages.addMessage("Output: {0}".format(output_points))
