"use client";

import React, { useState, Fragment } from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Folder } from "lucide-react";
import StatusBadge from "./ui/StatusBadge";
import DownloadButton from "./ui/DownloadButton";
import ProjectDropdown from "./ui/ProjectDropdown";
import FolderDropdown from "@/app/components/ui/FolderDropdown";
import SortableTableHeader from "./ui/SortableTableHeader";
import SimulationSteps from "./ui/SimulationSteps";
import { userStorage } from "../utils/guest";

interface Download {
  date: string;
  id: number;
  url?: string;
  filename?: string;
  created_at?: string;
  sample_size?: number;
  sample_name?: string;
  text_model?: string;
  evaluations_model?: string;
}

interface SimulationStep {
  label: string;
  instructions: string;
  temperature: number;
  measures?: Array<{ id: string; title: string; description: string; range: string }>;
}

interface Folder {
  folder_id: string;
  folder_name: string;
  created_at: string;
  project_count?: number;
}

interface Project {
  name: string;
  sample_name: string;
  sample_size?: number; // Sample size for the simulation
  status: string;
  progress?: number; // Progress percentage for running simulations
  downloads: Download[];
  steps: SimulationStep[];
  id?: string;
  experiment_id?: string; // Backend experiment ID for polling
  folder_id?: string | null;
  text_model?: string;
  evaluations_model?: string;
}

interface ProjectsTableProps {
  projects: Project[];
  folders?: Folder[];
  onDownload: (url: string, filename: string) => void;
  onRename: (projectId: string, currentName: string) => void;
  onModify?: (projectId: string) => Promise<boolean>;
  onDelete?: (projectId: string) => Promise<boolean>;
  onReplicate?: (projectId: string) => Promise<boolean>;
  onCopy?: (projectId: string) => Promise<boolean>;
  onRunAgain?: (projectId: string) => Promise<boolean>;
  onMoveToFolder?: (projectId: string) => void;
  onDropToFolder?: (projectId: string, folderId: string | null) => void;
  onRenameFolder?: (folderId: string, currentName: string) => void;
  onDeleteFolder?: (folderId: string) => void;
  onAddSimulationToFolder?: (folderId: string) => void;
  /** In-place rename: which project row is being renamed (experiment_id) */
  renamingProjectId?: string | null;
  /** In-place rename: current input value */
  renameValue?: string;
  onRenameValueChange?: (value: string) => void;
  onSaveRename?: () => void;
  onCancelRename?: () => void;
}

export default function ProjectsTable({
  projects,
  folders = [],
  onDownload,
  onRename,
  onModify,
  onDelete,
  onReplicate,
  onCopy,
  onRunAgain,
  onMoveToFolder,
  onDropToFolder,
  onRenameFolder,
  onDeleteFolder,
  onAddSimulationToFolder,
  renamingProjectId = null,
  renameValue = "",
  onRenameValueChange,
  onSaveRename,
  onCancelRename
}: ProjectsTableProps) {
  const [expandedRows, setExpandedRows] = useState<Set<string>>(() => {
    try {
      const stored = userStorage().getItem('dashboard_expandedRows');
      return stored ? new Set(JSON.parse(stored)) : new Set();
    } catch { return new Set(); }
  });
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(() => {
    try {
      const stored = userStorage().getItem('dashboard_expandedFolders');
      return stored ? new Set(JSON.parse(stored)) : new Set();
    } catch { return new Set(); }
  });
  const [projectDropdowns, setProjectDropdowns] = useState<Set<string>>(new Set());
  const [folderDropdowns, setFolderDropdowns] = useState<Set<string>>(new Set());
  const [sortConfig, setSortConfig] = useState<{key: string, direction: 'asc' | 'desc'} | null>(null);
  const [sortedProjects, setSortedProjects] = useState(projects);
  const [draggedProject, setDraggedProject] = useState<string | null>(null);
  const [dragOverFolder, setDragOverFolder] = useState<string | null | 'root'>(null);

  // Update sortedProjects when projects prop changes or sortConfig changes
  React.useEffect(() => {
    if (!sortConfig) {
      setSortedProjects(projects);
      return;
    }

    const sorted = [...projects].sort((a, b) => {
      const { key, direction } = sortConfig;
      
      if (key === 'name') {
        return direction === 'asc' 
          ? a.name.localeCompare(b.name) 
          : b.name.localeCompare(a.name);
      }
      
      if (key === 'sample_name') {
        return direction === 'asc' 
          ? a.sample_name.localeCompare(b.sample_name) 
          : b.sample_name.localeCompare(a.sample_name);
      }
      
      if (key === 'status') {
        return direction === 'asc' 
          ? a.status.localeCompare(b.status) 
          : b.status.localeCompare(a.status);
      }
      
      if (key === 'download_date') {
        // Sort by the most recent download date
        // Projects with no downloads go to the end
        const aHasDownloads = a.downloads.length > 0;
        const bHasDownloads = b.downloads.length > 0;
        
        // If one has downloads and the other doesn't, prioritize the one with downloads
        if (aHasDownloads && !bHasDownloads) return -1;
        if (!aHasDownloads && bHasDownloads) return 1;
        if (!aHasDownloads && !bHasDownloads) return 0;
        
        // Both have downloads, sort by date
        const aDate = new Date(a.downloads[0].created_at || a.downloads[0].date).getTime();
        const bDate = new Date(b.downloads[0].created_at || b.downloads[0].date).getTime();
        
        return direction === 'asc' 
          ? aDate - bDate 
          : bDate - aDate;
      }
      
      return 0;
    });
    
    setSortedProjects(sorted);
  }, [projects, sortConfig]);

  const toggleRowExpansion = (projectId: string) => {
    const newExpandedRows = new Set(expandedRows);
    if (expandedRows.has(projectId)) {
      newExpandedRows.delete(projectId);
    } else {
      newExpandedRows.add(projectId);
    }
    userStorage().setItem('dashboard_expandedRows', JSON.stringify([...newExpandedRows]));
    setExpandedRows(newExpandedRows);
  };

  const toggleProjectDropdown = (projectId: string) => {
    const newProjectDropdowns = new Set(projectDropdowns);
    if (projectDropdowns.has(projectId)) {
      newProjectDropdowns.delete(projectId);
    } else {
      newProjectDropdowns.add(projectId);
    }
    setProjectDropdowns(newProjectDropdowns);
  };

  const toggleFolderDropdown = (folderId: string) => {
    const newFolderDropdowns = new Set(folderDropdowns);
    if (folderDropdowns.has(folderId)) {
      newFolderDropdowns.delete(folderId);
    } else {
      newFolderDropdowns.add(folderId);
    }
    setFolderDropdowns(newFolderDropdowns);
  };

  const handleSort = (key: string) => {
    let direction: 'asc' | 'desc' = 'asc';
    if (sortConfig && sortConfig.key === key && sortConfig.direction === 'asc') {
      direction = 'desc';
    }
    setSortConfig({ key, direction });
    // The actual sorting is handled in the useEffect above
  };

  const toggleFolderExpansion = (folderId: string) => {
    const newExpandedFolders = new Set(expandedFolders);
    if (expandedFolders.has(folderId)) {
      newExpandedFolders.delete(folderId);
    } else {
      newExpandedFolders.add(folderId);
    }
    userStorage().setItem('dashboard_expandedFolders', JSON.stringify([...newExpandedFolders]));
    setExpandedFolders(newExpandedFolders);
  };

  const handleDragStart = (e: React.DragEvent, projectId: string) => {
    setDraggedProject(projectId);
    e.dataTransfer.effectAllowed = "move";
    // Store the project ID in dataTransfer for better compatibility
    e.dataTransfer.setData("text/plain", projectId);
    if (typeof document !== "undefined") document.body.style.cursor = "grabbing";
    // Allow dragging from anywhere
    e.stopPropagation();
  };

  const handleDragOver = (e: React.DragEvent, folderId: string | null | 'root') => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    setDragOverFolder(folderId === 'root' ? 'root' : folderId);
  };

  const handleDragLeave = () => {
    setDragOverFolder(null);
  };

  const handleDrop = (e: React.DragEvent, folderId: string | null) => {
    e.preventDefault();
    e.stopPropagation();
    // Get project ID from either draggedProject state or dataTransfer
    const projectId = draggedProject || e.dataTransfer.getData("text/plain");
    if (projectId && onDropToFolder) {
      onDropToFolder(projectId, folderId);
    }
    setDraggedProject(null);
    setDragOverFolder(null);
  };

  const handleDragEnd = () => {
    setDraggedProject(null);
    setDragOverFolder(null);
    if (typeof document !== "undefined") document.body.style.cursor = "";
  };

  // Group sorted projects by folder
  const projectsByFolder = new Map<string | null, Project[]>();
  sortedProjects.forEach(project => {
    // Handle both undefined and null folder_id - treat both as root (null)
    const folderId = (project.folder_id === undefined || project.folder_id === null) ? null : project.folder_id;
    if (!projectsByFolder.has(folderId)) {
      projectsByFolder.set(folderId, []);
    }
    projectsByFolder.get(folderId)!.push(project);
  });

  // Get folder name by ID
  const getFolderName = (folderId: string | null): string => {
    if (!folderId) return "Root";
    const folder = folders.find(f => f.folder_id === folderId);
    return folder ? folder.folder_name : "Unknown Folder";
  };

  const renderProjectRow = (project: Project, index: number, isInFolder: boolean = false, totalInGroup: number = 0) => {
    const projectIndex = sortedProjects.findIndex(p => p.id === project.id);
    // Use experiment_id if available, otherwise fall back to id
    const projectId = project.experiment_id || project.id;
    return (
      <Fragment key={project.id || index}>
        <tr 
          className={`cursor-pointer ${isInFolder ? 'bg-gray-50 hover:bg-gray-100' : 'hover:bg-gray-50'} ${draggedProject === projectId ? 'opacity-50' : ''}`}
          draggable={true}
          onDragStart={(e) => {
            if (projectId) {
              handleDragStart(e, projectId);
            }
          }}
          onDragEnd={handleDragEnd}
          onDragOver={(e) => {
            // Prevent default to allow drop
            e.preventDefault();
          }}
          onClick={() => {
            if (draggedProject) return;
            toggleRowExpansion(project.id!);
          }}
          onDoubleClick={() => projectId && onModify?.(projectId)}
        >
          <td className="px-6 py-4">
            {isInFolder ? (
              <div className="ml-4">
                <div className="flex items-center justify-between">
                  {renamingProjectId && (project.id === renamingProjectId || project.experiment_id === renamingProjectId) ? (
                    <>
                      <div className="flex items-center gap-2 flex-1 min-w-0">
                        <input
                          type="text"
                          value={renameValue}
                          onChange={(e) => onRenameValueChange?.(e.target.value)}
                          onClick={(e) => e.stopPropagation()}
                          className="text-sm font-medium text-gray-900 bg-white border border-gray-300 rounded px-2 py-1 focus:outline-none focus:ring-2 focus:ring-blue-500 min-w-0 flex-1"
                          autoFocus
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              onSaveRename?.();
                            } else if (e.key === 'Escape') {
                              onCancelRename?.();
                            }
                          }}
                        />
                        <button
                          onClick={(e) => { e.stopPropagation(); onSaveRename?.(); }}
                          className="text-green-600 hover:text-green-800 text-xs font-medium flex-shrink-0"
                        >
                          Save
                        </button>
                        <button
                          onClick={(e) => { e.stopPropagation(); onCancelRename?.(); }}
                          className="text-gray-500 hover:text-gray-700 text-xs font-medium flex-shrink-0"
                        >
                          Cancel
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="flex items-center gap-2 text-left">
                        <span className="font-medium text-gray-900">{project.name}</span>
                      </div>
                      <ProjectDropdown
                        isOpen={projectDropdowns.has(project.id!)}
                        onToggle={() => toggleProjectDropdown(project.id!)}
                        position={projectIndex >= projects.length - 2 ? 'top' : 'bottom'}
                        onRename={() => {
                          onRename(project.id!, project.name);
                          toggleProjectDropdown(project.id!);
                        }}
                        onReplicate={() => onReplicate?.(project.id!)}
                        onCopy={() => onCopy?.(project.id!)}
                        onRunAgain={() => onRunAgain?.(project.id!)}
                        onModify={() => onModify?.(project.id!)}
                        onDelete={() => onDelete?.(project.id!)}
                        onMoveToFolder={(folderId) => {
                          if (projectId && onDropToFolder) {
                            onDropToFolder(projectId, folderId);
                          }
                        }}
                        folders={folders}
                        currentFolderId={project.folder_id}
                      />
                    </>
                  )}
                </div>
              </div>
            ) : (
              <div className="flex items-center justify-between">
                {renamingProjectId && (project.id === renamingProjectId || project.experiment_id === renamingProjectId) ? (
                  <>
                    <div className="flex items-center gap-2 flex-1 min-w-0">
                      <input
                        type="text"
                        value={renameValue}
                        onChange={(e) => onRenameValueChange?.(e.target.value)}
                        onClick={(e) => e.stopPropagation()}
                        className="text-sm font-medium text-gray-900 bg-white border border-gray-300 rounded px-2 py-1 focus:outline-none focus:ring-2 focus:ring-blue-500 min-w-0 flex-1"
                        autoFocus
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            onSaveRename?.();
                          } else if (e.key === 'Escape') {
                            onCancelRename?.();
                          }
                        }}
                      />
                      <button
                        onClick={(e) => { e.stopPropagation(); onSaveRename?.(); }}
                        className="text-green-600 hover:text-green-800 text-xs font-medium flex-shrink-0"
                      >
                        Save
                      </button>
                      <button
                        onClick={(e) => { e.stopPropagation(); onCancelRename?.(); }}
                        className="text-gray-500 hover:text-gray-700 text-xs font-medium flex-shrink-0"
                      >
                        Cancel
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="flex items-center gap-2 text-left">
                      <span className="font-medium text-gray-900">{project.name}</span>
                    </div>
                    <ProjectDropdown
                      isOpen={projectDropdowns.has(project.id!)}
                      onToggle={() => toggleProjectDropdown(project.id!)}
                      position={projectIndex >= projects.length - 2 ? 'top' : 'bottom'}
                      onRename={() => {
                        onRename(project.id!, project.name);
                        toggleProjectDropdown(project.id!);
                      }}
                      onReplicate={() => onReplicate?.(project.id!)}
                      onCopy={() => onCopy?.(project.id!)}
                      onRunAgain={() => onRunAgain?.(project.id!)}
                      onModify={() => onModify?.(project.id!)}
                      onDelete={() => onDelete?.(project.id!)}
                      onMoveToFolder={(folderId) => {
                        if (projectId && onDropToFolder) {
                          onDropToFolder(projectId, folderId);
                        }
                      }}
                      folders={folders}
                      currentFolderId={project.folder_id}
                    />
                  </>
                )}
              </div>
            )}
          </td>
          <td className="px-6 py-4">
            <StatusBadge status={project.status} progress={project.progress} />
          </td>
          <td className="px-6 py-4 text-sm text-gray-900">
            {project.sample_size ?? 10}
          </td>
          <td className="px-6 py-4 text-sm text-gray-900">
            {project.sample_name}
          </td>
          <td className="px-6 py-4 text-sm text-gray-900">
            {project.text_model ? (project.text_model.charAt(0).toUpperCase() + project.text_model.slice(1)) : "—"}
          </td>
          <td className="px-6 py-4 text-sm text-gray-900">
            {project.evaluations_model ? (project.evaluations_model.charAt(0).toUpperCase() + project.evaluations_model.slice(1)) : "—"}
          </td>
          <td className="px-6 py-4">
            <div className="space-y-1">
              {project.downloads.slice(0, 3).map((download) => (
                <DownloadButton
                  key={download.id}
                  date={download.date}
                  onClick={() => onDownload(download.url || '', download.filename || project.name)}
                  sampleSize={download.sample_size}
                  sampleName={download.sample_name}
                  textModel={download.text_model}
                  evaluationsModel={download.evaluations_model}
                />
              ))}
            </div>
          </td>
          <td className="px-6 py-4"></td>
        </tr>
        
        {expandedRows.has(project.id!) && (
          <tr>
            <td colSpan={8} className="px-6 py-4 bg-gray-50">
              <div className="flex gap-6" style={{marginLeft: isInFolder ? '32px' : '8px'}}>
                <SimulationSteps steps={project.steps} />
              </div>
            </td>
          </tr>
        )}
      </Fragment>
    );
  };

  // Get root projects
  const rootProjects = projectsByFolder.get(null) || [];
  
  // Sort folders - respect sortConfig when sorting by name
  const sortedFolders = [...folders].sort((a, b) => {
    if (sortConfig && sortConfig.key === 'name') {
      return sortConfig.direction === 'asc'
        ? a.folder_name.localeCompare(b.folder_name)
        : b.folder_name.localeCompare(a.folder_name);
    }
    // Default: alphabetical by name
    return a.folder_name.localeCompare(b.folder_name);
  });
  
  // Check if we have any projects at all
  const hasAnyProjects = projects.length > 0;
  const hasRootProjects = rootProjects.length > 0;
  const hasFolderProjects = folders.some(folder => (projectsByFolder.get(folder.folder_id) || []).length > 0);

  return (
    <div className="rounded-lg border border-gray-200" style={{ backgroundColor: 'hsl(0, 0%, 100%)' }}>
      <div className="overflow-hidden">
        <table className="w-full">
          <thead>
            <tr>
              <SortableTableHeader label="Simulation Name" sortKey="name" onSort={handleSort} currentSort={sortConfig} />
              <SortableTableHeader label="Status" sortKey="status" onSort={handleSort} currentSort={sortConfig} />
              <th className="px-6 py-3 text-left text-sm font-medium text-gray-700">Sample Size</th>
              <SortableTableHeader label="Sample Name" sortKey="sample_name" onSort={handleSort} currentSort={sortConfig} />
              <th className="px-6 py-3 text-left text-sm font-medium text-gray-700">Text Model</th>
              <th className="px-6 py-3 text-left text-sm font-medium text-gray-700">Evaluations Model</th>
              <SortableTableHeader label="Data Download" sortKey="download_date" onSort={handleSort} currentSort={sortConfig} />
              <th className="px-6 py-3 text-left text-sm font-medium text-gray-700"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {/* Render folders with their projects - at the top, sorted alphabetically */}
            {sortedFolders.map((folder) => {
              const folderProjects = projectsByFolder.get(folder.folder_id) || [];
              // Always show folders, even if empty

              return (
                <Fragment key={folder.folder_id}>
                  <tr
                    className={`bg-gray-50 hover:bg-accent/50 ${dragOverFolder === folder.folder_id ? 'bg-blue-50' : ''}`}
                    onDragOver={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      handleDragOver(e, folder.folder_id);
                    }}
                    onDragLeave={handleDragLeave}
                    onDrop={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      handleDrop(e, folder.folder_id);
                    }}
                  >
                    <td 
                      className="px-6 py-3 bg-gray-50"
                      onDragOver={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        handleDragOver(e, folder.folder_id);
                      }}
                      onDrop={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        handleDrop(e, folder.folder_id);
                      }}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2 text-left pointer-events-auto">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              if (draggedProject) return;
                              toggleFolderExpansion(folder.folder_id);
                            }}
                            onMouseDown={(e) => e.stopPropagation()}
                            className="w-8 h-8 flex items-center justify-center flex-shrink-0 rounded hover:bg-gray-200/80 transition-colors"
                            onDragOver={(e) => {
                              e.preventDefault();
                              e.stopPropagation();
                              handleDragOver(e, folder.folder_id);
                            }}
                          >
                            <ChevronDown 
                              className={`w-4 h-4 transition-transform ${
                                expandedFolders.has(folder.folder_id) ? '' : '-rotate-90'
                              }`}
                            />
                          </button>
                          <Folder className="w-4 h-4 text-blue-600 flex-shrink-0" />
                          <span className="font-medium text-gray-900">{folder.folder_name}</span>
                          <span className="text-sm text-gray-500 ml-2">
                            ({folderProjects.length} {folderProjects.length === 1 ? 'simulation' : 'simulations'})
                          </span>
                        </div>
                        <FolderDropdown
                          isOpen={folderDropdowns.has(folder.folder_id)}
                          onToggle={() => toggleFolderDropdown(folder.folder_id)}
                          position={sortedFolders.indexOf(folder) >= sortedFolders.length - 2 ? 'top' : 'bottom'}
                          onAddSimulation={() => onAddSimulationToFolder?.(folder.folder_id)}
                          onRename={() => onRenameFolder?.(folder.folder_id, folder.folder_name)}
                          onDelete={() => onDeleteFolder?.(folder.folder_id)}
                        />
                      </div>
                    </td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                    <td className="px-6 py-3 bg-gray-50"></td>
                  </tr>
                  {expandedFolders.has(folder.folder_id) && folderProjects.map((project, idx) => 
                    renderProjectRow(project, idx, true, folderProjects.length)
                  )}
                </Fragment>
              );
            })}
            
            {/* Divider between folders and root projects */}
            {sortedFolders.length > 0 && rootProjects.length > 0 && (
              <tr>
                <td colSpan={100} className="p-0 h-0 border-t-4 border-gray-200"></td>
              </tr>
            )}

            {/* Render root projects (no folder) - after folders, without header */}
            {rootProjects.map((project, idx) =>
              renderProjectRow(project, idx, false, rootProjects.length)
            )}
            
            {/* Fallback: if no projects are showing and we have projects, show them all as root */}
            {hasAnyProjects && !hasRootProjects && !hasFolderProjects && (
              <>
                {sortedProjects.map((project, idx) => 
                  renderProjectRow(project, idx, false, sortedProjects.length)
                )}
              </>
            )}
          </tbody>
        </table>
      </div>
      
      {/* Fixed drop zone portal for removing from folders - shows when dragging a project that's in a folder */}
      {draggedProject && sortedProjects.find(p => (p.experiment_id || p.id) === draggedProject)?.folder_id && typeof document !== 'undefined' && createPortal(
        <div
          className={`fixed bottom-0 left-0 right-0 p-4 bg-white border-t border-gray-200 shadow-lg z-50 ${dragOverFolder === 'root' ? 'bg-blue-50' : ''}`}
          onDragOver={(e) => handleDragOver(e, 'root')}
          onDragLeave={handleDragLeave}
          onDrop={(e) => handleDrop(e, null)}
        >
          <div className={`flex items-center justify-center gap-2 text-sm border-2 border-dashed rounded-lg py-4 max-w-4xl mx-auto ${dragOverFolder === 'root' ? 'border-blue-400 text-blue-600 bg-blue-100' : 'border-gray-300 text-gray-500 bg-gray-50'}`}>
            <Folder className="w-4 h-4 text-blue-600" />
            <span>Drop here to remove from folder</span>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}